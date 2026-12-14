"""Lines of a cart (one item + quantity). Adding a line reserves stock; removing it returns it."""

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CustomerUser, DbSession
from app.api.lookups import (
    ensure_cart_access,
    ensure_cart_is_pending,
    get_cart_item_or_404,
    get_cart_or_404,
    get_item_or_404,
)
from app.api.mappers import cart_item_out
from app.api.responses import errors
from app.models.entities import CartItem
from app.schemas.schemas import CartItemCreate, CartItemOut, CartItemUpdate
from app.services.inventory import release_stock, reserve_stock

router = APIRouter(prefix="/carts/cartItems", tags=["Cart items"])

NOT_ENOUGH_STOCK = "Nema dovoljno artikala na lageru"


def _load_own_pending_line(db: DbSession, line_id: str, user: CustomerUser) -> CartItem:
    """Find a cart line that belongs to the customer's own, still pending cart."""
    line = get_cart_item_or_404(db, line_id)
    cart = get_cart_or_404(db, line.cart_id)
    ensure_cart_access(cart, user)
    ensure_cart_is_pending(cart)
    return line


@router.get(
    "/{line_id}",
    response_model=CartItemOut,
    summary="Get one cart line",
    responses=errors(401, 403, 404),
)
def get_cart_line(line_id: str, db: DbSession, user: CustomerUser) -> CartItemOut:
    """**Roles:** Customer (own carts only)."""
    line = get_cart_item_or_404(db, line_id)
    ensure_cart_access(get_cart_or_404(db, line.cart_id), user)
    return cart_item_out(line)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CartItemOut,
    summary="Add an item to a cart",
    responses=errors(400, 401, 403, 404, 409),
)
def add_cart_line(data: CartItemCreate, db: DbSession, user: CustomerUser) -> CartItemOut:
    """**Roles:** Customer (own pending cart only).

    Reserves `quantity` units of the item (400 if there is not enough stock) and stores the
    current price in the cart line. An item can appear only once per cart (409).
    """
    cart = get_cart_or_404(db, data.cart_id)
    ensure_cart_access(cart, user)
    ensure_cart_is_pending(cart)
    item = get_item_or_404(db, data.item_id)

    already_in_cart = db.scalar(
        select(CartItem.id).where(CartItem.cart_id == cart.id, CartItem.item_id == item.id)
    )
    if already_in_cart:
        raise HTTPException(409, "Item already exists in cart")

    if not reserve_stock(db, item.id, data.quantity):
        db.rollback()
        raise HTTPException(400, NOT_ENOUGH_STOCK)

    line = CartItem(
        item_id=item.id,
        cart_id=cart.id,
        quantity=data.quantity,
        item_price=item.price,
        total_price=item.price * data.quantity,
    )
    db.add(line)
    try:
        db.commit()
    except IntegrityError:
        # A parallel request added the same item first; the stock reservation is rolled back too.
        db.rollback()
        raise HTTPException(409, "Item already exists in cart")
    db.refresh(line)
    return cart_item_out(line)


@router.put(
    "/{line_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Change the quantity of a cart line",
    responses=errors(400, 401, 403, 404, 409),
)
def update_cart_line(
    line_id: str,
    data: CartItemUpdate,
    db: DbSession,
    user: CustomerUser,
) -> Response:
    """**Roles:** Customer (own pending cart only). Stock is adjusted by the difference."""
    line = _load_own_pending_line(db, line_id, user)

    difference = data.quantity - line.quantity
    if difference > 0:
        if not reserve_stock(db, line.item_id, difference):
            db.rollback()
            raise HTTPException(400, NOT_ENOUGH_STOCK)
    elif difference < 0:
        release_stock(db, line.item_id, -difference)

    line.quantity = data.quantity
    line.total_price = line.item_price * data.quantity
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{line_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Remove a line from a cart",
    responses=errors(401, 403, 404, 409),
)
def delete_cart_line(line_id: str, db: DbSession, user: CustomerUser) -> Response:
    """**Roles:** Customer (own pending cart only). The reserved stock is returned."""
    line = _load_own_pending_line(db, line_id, user)
    release_stock(db, line.item_id, line.quantity)
    db.delete(line)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
