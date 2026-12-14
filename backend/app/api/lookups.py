"""Load an entity or answer with the matching HTTP error."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.entities import Cart, CartItem, Item, PaymentStatus, Role, User


def cart_query():
    """SELECT for carts that also loads their lines and the item of every line."""
    return select(Cart).options(selectinload(Cart.cart_items).selectinload(CartItem.item))


def get_cart_or_404(db: Session, cart_id: str) -> Cart:
    cart = db.scalar(cart_query().where(Cart.id == cart_id))
    if cart is None:
        raise HTTPException(404, "Cart not found")
    return cart


def get_cart_item_or_404(db: Session, line_id: str) -> CartItem:
    line = db.get(CartItem, line_id)
    if line is None:
        raise HTTPException(404, "Cart item not found")
    return line


def get_item_or_404(db: Session, item_id: str) -> Item:
    item = db.get(Item, item_id)
    if item is None or item.is_deleted:
        raise HTTPException(404, "Item not found")
    return item


def get_user_or_404(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None or user.is_deleted:
        raise HTTPException(404, "User not found")
    return user


def ensure_cart_access(cart: Cart, user: User) -> None:
    """Customers may only touch their own carts; staff may see all of them."""
    if user.role == Role.CUSTOMER and cart.customer_id != user.id:
        raise HTTPException(403, "Forbidden")


def ensure_cart_is_pending(cart: Cart, message: str = "Cart is not pending") -> None:
    if cart.payment_status != PaymentStatus.PENDING:
        raise HTTPException(409, message)


def ensure_own_account_or_admin(user: User, target_user_id: str) -> None:
    """Admins may access any account; customers only their own. Employees have no access."""
    if user.role not in (Role.ADMIN, Role.CUSTOMER):
        raise HTTPException(403, "Forbidden")
    if user.role != Role.ADMIN and user.id != target_user_id:
        raise HTTPException(403, "Forbidden")
