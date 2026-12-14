"""Apply Stripe webhook events to carts."""

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.entities import Cart, PaymentStatus, ProcessedStripeEvent

log = logging.getLogger("musicwebshop.stripe")

SESSION_COMPLETED = "checkout.session.completed"
ASYNC_PAYMENT_SUCCEEDED = "checkout.session.async_payment_succeeded"
ASYNC_PAYMENT_FAILED = "checkout.session.async_payment_failed"
SESSION_EXPIRED = "checkout.session.expired"
PAYMENT_INTENT_FAILED = "payment_intent.payment_failed"


def _find_cart_id(stripe_object) -> str | None:
    """The cart ID is sent as ``client_reference_id`` and as ``metadata.cartId``."""
    cart_id = getattr(stripe_object, "client_reference_id", None)
    if cart_id:
        return cart_id
    metadata = stripe_object.get("metadata") or {}
    return metadata.get("cartId")


def _find_cart(db: Session, event_type: str, stripe_object) -> Cart | None:
    cart_id = _find_cart_id(stripe_object)
    if cart_id:
        return db.get(Cart, cart_id)
    if event_type == PAYMENT_INTENT_FAILED and getattr(stripe_object, "id", None):
        stmt = select(Cart).where(Cart.stripe_payment_intent_id == stripe_object.id)
        return db.scalar(stmt)
    return None


def _apply_event(cart: Cart, event_type: str, stripe_object) -> None:
    """Move ``cart`` to its new payment status.

    A paid cart is final: Stripe may deliver events late or out of order (for example an old
    "expired" or "payment failed" event after the successful payment), and those must never
    turn a paid order back into an unpaid one.
    """
    if cart.payment_status == PaymentStatus.PAID:
        return

    if event_type in (SESSION_COMPLETED, ASYNC_PAYMENT_SUCCEEDED):
        paid = (
            event_type == ASYNC_PAYMENT_SUCCEEDED
            or getattr(stripe_object, "payment_status", None) == "paid"
        )
        if paid:
            cart.payment_status = PaymentStatus.PAID
            cart.stripe_payment_intent_id = getattr(stripe_object, "payment_intent", None)
        else:
            # Completed but not paid yet (asynchronous payment method): wait for the result.
            cart.payment_status = PaymentStatus.PENDING
    elif event_type in (ASYNC_PAYMENT_FAILED, PAYMENT_INTENT_FAILED):
        cart.payment_status = PaymentStatus.FAILED
    elif event_type == SESSION_EXPIRED and cart.payment_status == PaymentStatus.PENDING:
        cart.payment_status = PaymentStatus.FAILED


def process_stripe_event(db: Session, event) -> None:
    """Handle one verified Stripe event exactly once (duplicates are ignored)."""
    if db.get(ProcessedStripeEvent, event.id):
        return

    cart = _find_cart(db, event.type, event.data.object)
    if cart is not None:
        _apply_event(cart, event.type, event.data.object)

    db.add(ProcessedStripeEvent(event_id=event.id))
    try:
        db.commit()
    except IntegrityError:
        # The same event was delivered twice at the same moment; the other request handled it.
        db.rollback()
        log.info("Stripe event %s was already processed by a parallel request", event.id)
