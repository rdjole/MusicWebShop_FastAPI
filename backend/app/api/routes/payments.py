"""Stripe Checkout payments."""

import logging
from urllib.parse import urlparse

import stripe
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from app.api.deps import CurrentUser, CustomerUser, DbSession
from app.api.lookups import ensure_cart_access, get_cart_or_404
from app.api.responses import errors
from app.core.config import settings
from app.models.entities import PaymentStatus
from app.schemas.schemas import (
    CheckoutIn,
    CheckoutSessionOut,
    PaymentStatusOut,
    WebhookAck,
)
from app.services.stripe_events import process_stripe_event

log = logging.getLogger("musicwebshop.stripe")

router = APIRouter(prefix="/payments", tags=["Payments"])


def _is_allowed_redirect(url: str) -> bool:
    """Stripe redirects the buyer to this URL, so it must belong to one of our own frontends."""
    parts = urlparse(url)
    return f"{parts.scheme}://{parts.netloc}" in settings.cors_origin_list


@router.post(
    "/create-checkout-session",
    response_model=CheckoutSessionOut,
    summary="Create a Stripe Checkout session",
    responses=errors(400, 401, 403, 404, 409, 502, 503),
)
def create_checkout_session(
    data: CheckoutIn,
    db: DbSession,
    user: CustomerUser,
) -> CheckoutSessionOut:
    """**Roles:** Customer (own cart only).

    Returns the Stripe-hosted page (`sessionUrl`) the browser must be redirected to. The cart
    becomes `paid` only when Stripe calls the webhook - never because of the redirect.
    """
    cart = get_cart_or_404(db, data.cart_id)
    ensure_cart_access(cart, user)
    if not cart.cart_items:
        raise HTTPException(409, "Cart must contain at least one item")
    if cart.payment_status == PaymentStatus.PAID:
        raise HTTPException(409, "Cart already paid")
    if not settings.stripe_secret_key:
        raise HTTPException(503, "Stripe is not configured")
    if not (_is_allowed_redirect(data.success_url) and _is_allowed_redirect(data.cancel_url)):
        raise HTTPException(400, "successUrl and cancelUrl must belong to an allowed origin")

    line_items = [
        {
            "price_data": {
                "currency": "rsd",
                "unit_amount": int((line.item_price * 100).to_integral_value()),
                "product_data": {
                    "name": line.item.name,
                    "description": f"{line.item.author} - {line.item.type}",
                },
            },
            "quantity": line.quantity,
        }
        for line in cart.cart_items
    ]
    metadata = {"cartId": cart.id, "customerId": user.id}

    try:
        session = stripe.checkout.Session.create(
            api_key=settings.stripe_secret_key,
            payment_method_types=["card"],
            mode="payment",
            success_url=data.success_url,
            cancel_url=data.cancel_url,
            client_reference_id=cart.id,
            metadata=metadata,
            # Also stored on the PaymentIntent so "payment failed" events can find the cart.
            payment_intent_data={"metadata": metadata},
            line_items=line_items,
        )
    except stripe.StripeError as error:
        log.exception("Stripe checkout session creation failed")
        raise HTTPException(502, f"Stripe checkout failed: {type(error).__name__}")

    cart.stripe_session_id = session.id
    db.commit()
    return CheckoutSessionOut(session_id=session.id, session_url=session.url)


@router.get(
    "/status/{cart_id}",
    response_model=PaymentStatusOut,
    summary="Get the payment status of a cart",
    responses=errors(401, 403, 404),
)
def get_payment_status(cart_id: str, db: DbSession, user: CurrentUser) -> PaymentStatusOut:
    """**Roles:** Customer (own carts only), Employee, Admin.

    The web shop polls this after returning from Stripe until the status is no longer `pending`.
    """
    cart = get_cart_or_404(db, cart_id)
    ensure_cart_access(cart, user)
    return PaymentStatusOut(
        cart_id=cart.id,
        status=cart.payment_status,
        stripe_session_id=cart.stripe_session_id,
    )


@router.post(
    "/webhook",
    response_model=WebhookAck,
    summary="Stripe webhook (called by Stripe only)",
    responses=errors(400, 503),
)
async def stripe_webhook(request: Request, db: DbSession) -> WebhookAck:
    """Not for browsers. Stripe signs every call; calls with a bad signature get **400**.

    Handled events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`,
    `checkout.session.async_payment_failed`, `checkout.session.expired` and
    `payment_intent.payment_failed`. Every event ID is processed only once, and a `paid` cart is
    never changed again.
    """
    if not settings.stripe_webhook_secret:
        raise HTTPException(503, "Stripe webhook is not configured")

    payload = await request.body()
    signature = request.headers.get("Stripe-Signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
    except Exception:
        raise HTTPException(400, "Invalid Stripe webhook signature or payload")

    await run_in_threadpool(process_stripe_event, db, event)
    return WebhookAck(received=True)
