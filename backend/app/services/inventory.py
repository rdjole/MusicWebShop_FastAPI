"""Stock changes. Both functions are single atomic SQL statements, so concurrent requests
can never oversell an item or lose a returned unit."""

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.entities import Item


def reserve_stock(db: Session, item_id: str, quantity: int) -> bool:
    """Take ``quantity`` units out of stock. Returns False (and changes nothing) if too few."""
    result = db.execute(
        update(Item)
        .where(Item.id == item_id, Item.stock >= quantity)
        .values(stock=Item.stock - quantity)
    )
    return result.rowcount == 1


def release_stock(db: Session, item_id: str, quantity: int) -> None:
    """Put ``quantity`` units back into stock."""
    db.execute(update(Item).where(Item.id == item_id).values(stock=Item.stock + quantity))
