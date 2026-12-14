"""Convert ORM entities to response models."""

from app.models.entities import Cart, CartItem
from app.schemas.schemas import CartItemDetailedOut, CartItemOut, CartOut


def cart_item_out(line: CartItem) -> CartItemOut:
    return CartItemOut(
        id=line.id,
        item_id=line.item_id,
        cart_id=line.cart_id,
        quantity=line.quantity,
        item_price=line.item_price,
        total_price=line.total_price,
    )


def cart_item_detailed_out(line: CartItem) -> CartItemDetailedOut:
    return CartItemDetailedOut(
        id=line.id,
        item_id=line.item_id,
        cart_id=line.cart_id,
        quantity=line.quantity,
        item_price=line.item_price,
        total_price=line.total_price,
        name=line.item.name,
        author=line.item.author,
        type=line.item.type,
    )


def cart_out(cart: Cart) -> CartOut:
    return CartOut(
        id=cart.id,
        customer_id=cart.customer_id,
        items=[cart_item_detailed_out(line) for line in cart.cart_items],
        date_created=cart.date_created,
        payment_status=cart.payment_status,
        stripe_session_id=cart.stripe_session_id,
    )
