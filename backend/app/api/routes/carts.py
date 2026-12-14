"""Carts (orders). A cart is `pending` until Stripe confirms the payment."""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func

from app.api.deps import CurrentUser, CustomerUser, DbSession, StaffUser
from app.api.lookups import (
    cart_query,
    ensure_cart_access,
    ensure_cart_is_pending,
    get_cart_or_404,
)
from app.api.mappers import cart_out
from app.api.pagination import PagingParams, paginate
from app.api.responses import errors
from app.models.entities import Cart, PaymentStatus
from app.schemas.schemas import CartOut, CartPage
from app.services.inventory import release_stock

router = APIRouter(prefix="/carts", tags=["Carts"])


def _parse_date(value: str) -> str | None:
    """Return ``YYYY-MM-DD`` (in UTC) for an ISO date/time string, or None if it is invalid."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.date().isoformat()


@router.get(
    "",
    response_model=CartPage,
    summary="List all carts",
    responses=errors(400, 401, 403),
)
def list_carts(
    db: DbSession,
    _: StaffUser,
    paging: PagingParams,
    customer_id: str | None = Query(None, alias="customerId", description="Only this customer."),
    date: str | None = Query(
        None, description="Created on this day (ISO date); ignored if invalid."
    ),
    payment_status: str | None = Query(
        None,
        alias="paymentStatus",
        description="`pending`, `paid` or `failed`.",
    ),
    sort_by: str | None = Query(
        None,
        alias="sortBy",
        description="`date_asc` or `date_desc` (default).",
    ),
) -> CartPage:
    """**Roles:** Admin, Employee. Used by the admin "orders" page."""
    stmt = cart_query()
    if customer_id:
        stmt = stmt.where(Cart.customer_id == customer_id)
    if payment_status:
        stmt = stmt.where(Cart.payment_status == payment_status)
    if date and (day := _parse_date(date)):
        stmt = stmt.where(func.date(Cart.date_created) == day)

    newest_first = sort_by != "date_asc"
    ordering = Cart.date_created.desc() if newest_first else Cart.date_created.asc()
    stmt = stmt.order_by(ordering, Cart.id)

    rows, page_info = paginate(db, stmt, paging)
    return CartPage(items=[cart_out(row) for row in rows], **page_info)


@router.get(
    "/active",
    response_model=CartOut,
    summary="Get my newest pending cart",
    responses=errors(401, 403, 404),
)
def get_active_cart(db: DbSession, user: CustomerUser) -> CartOut:
    """**Roles:** Customer. Returns 404 when the customer has no pending cart."""
    stmt = (
        cart_query()
        .where(Cart.customer_id == user.id, Cart.payment_status == PaymentStatus.PENDING)
        .order_by(Cart.date_created.desc())
    )
    cart = db.scalar(stmt)
    if cart is None:
        raise HTTPException(404, "Active cart not found")
    return cart_out(cart)


@router.get(
    "/{cart_id}",
    response_model=CartOut,
    summary="Get one cart",
    responses=errors(401, 403, 404),
)
def get_cart(cart_id: str, db: DbSession, user: CurrentUser) -> CartOut:
    """**Roles:** Customer (own carts only), Employee, Admin."""
    cart = get_cart_or_404(db, cart_id)
    ensure_cart_access(cart, user)
    return cart_out(cart)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CartOut,
    summary="Create an empty cart",
    responses=errors(401, 403),
)
def create_cart(db: DbSession, user: CustomerUser) -> CartOut:
    """**Roles:** Customer. The cart always belongs to the signed-in customer."""
    cart = Cart(customer_id=user.id)
    db.add(cart)
    db.commit()
    db.refresh(cart)
    return cart_out(cart)


@router.delete(
    "/{cart_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a pending cart",
    responses=errors(401, 403, 404, 409),
)
def delete_cart(cart_id: str, db: DbSession, user: CustomerUser) -> Response:
    """**Roles:** Customer (own carts only). Reserved stock is returned to the catalogue."""
    cart = get_cart_or_404(db, cart_id)
    ensure_cart_access(cart, user)
    ensure_cart_is_pending(cart, "Only pending carts can be deleted")

    for line in cart.cart_items:
        release_stock(db, line.item_id, line.quantity)
    db.delete(cart)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
