"""Item (music record) catalogue."""

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import select

from app.api.deps import DbSession, StaffUser
from app.api.lookups import get_item_or_404
from app.api.pagination import (
    PagingParams,
    apply_sort,
    contains_filter,
    paginate,
    sort_description,
)
from app.api.responses import errors
from app.models.entities import Item
from app.schemas.schemas import ItemIn, ItemOut, ItemPage, StockOut

router = APIRouter(prefix="/items", tags=["Items"])

SORTABLE_COLUMNS = {
    "name": Item.name,
    "author": Item.author,
    "genre": Item.genre,
    "type": Item.type,
    "format": Item.format,
    "label": Item.label,
    "price": Item.price,
    "year": Item.year,
}


@router.get(
    "",
    response_model=ItemPage,
    summary="List items",
    responses=errors(400),
)
def list_items(
    db: DbSession,
    paging: PagingParams,
    name: str | None = Query(None, description="Title contains (case-insensitive)."),
    author: str | None = Query(None, description="Artist contains (case-insensitive)."),
    year: str | None = Query(None, description="Exact release year; ignored if not a number."),
    genre: str | None = Query(None, description="Genre contains (case-insensitive)."),
    item_type: str | None = Query(None, alias="type", description="Type contains."),
    item_format: str | None = Query(None, alias="format", description="Format contains."),
    label: str | None = Query(None, description="Record label contains."),
    sort_by: str | None = Query(
        None,
        alias="sortBy",
        description=sort_description(*SORTABLE_COLUMNS) + " Default: `name_asc`.",
    ),
) -> ItemPage:
    """Public endpoint: paginated, filterable and sortable catalogue (deleted items are hidden)."""
    stmt = select(Item).where(Item.is_deleted.is_(False))
    stmt = contains_filter(stmt, Item.name, name)
    stmt = contains_filter(stmt, Item.author, author)
    stmt = contains_filter(stmt, Item.genre, genre)
    stmt = contains_filter(stmt, Item.type, item_type)
    stmt = contains_filter(stmt, Item.format, item_format)
    stmt = contains_filter(stmt, Item.label, label)
    if year and year.isdigit():
        stmt = stmt.where(Item.year == int(year))
    stmt = apply_sort(stmt, sort_by, SORTABLE_COLUMNS, default=Item.name, tiebreaker=Item.id)

    rows, page_info = paginate(db, stmt, paging)
    return ItemPage(items=[ItemOut.model_validate(row) for row in rows], **page_info)


@router.get(
    "/{item_id}",
    response_model=ItemOut,
    summary="Get one item",
    responses=errors(404),
)
def get_item(item_id: str, db: DbSession) -> ItemOut:
    """Public endpoint."""
    return ItemOut.model_validate(get_item_or_404(db, item_id))


@router.get(
    "/{item_id}/stock",
    response_model=StockOut,
    summary="Get the current stock of an item",
    responses=errors(404),
)
def get_item_stock(item_id: str, db: DbSession) -> StockOut:
    """Public endpoint. The web shop polls this after cart changes."""
    item = get_item_or_404(db, item_id)
    return StockOut(id=item.id, stock=item.stock)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ItemOut,
    summary="Create an item",
    responses=errors(400, 401, 403),
)
def create_item(data: ItemIn, db: DbSession, _: StaffUser) -> ItemOut:
    """**Roles:** Admin, Employee."""
    item = Item(**data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return ItemOut.model_validate(item)


@router.put(
    "/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Update an item",
    responses=errors(400, 401, 403, 404),
)
def update_item(item_id: str, data: ItemIn, db: DbSession, _: StaffUser) -> Response:
    """**Roles:** Admin, Employee. Replaces all editable fields (including the stock)."""
    item = get_item_or_404(db, item_id)
    for field, value in data.model_dump().items():
        setattr(item, field, value)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete an item (soft delete)",
    responses=errors(401, 403, 404),
)
def delete_item(item_id: str, db: DbSession, _: StaffUser) -> Response:
    """**Roles:** Admin, Employee. The item is only hidden, so old orders keep their data."""
    item = get_item_or_404(db, item_id)
    item.is_deleted = True
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
