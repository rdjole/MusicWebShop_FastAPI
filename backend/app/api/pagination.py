"""Paging, sorting and text-filter helpers shared by the list endpoints."""

from math import ceil
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy import Select, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

DEFAULT_PAGE_SIZE = 10
MAX_PAGE_SIZE = 100
MAX_PAGE_NUMBER = 1_000_000


class Paging:
    """``pageNumber`` / ``pageSize`` query parameters.

    Like the .NET API, non-positive values fall back to the defaults. Very large values are
    capped so that a single request cannot ask for the whole table (or overflow the database).
    """

    def __init__(
        self,
        page_number: int = Query(1, alias="pageNumber", description="1-based page number."),
        page_size: int = Query(
            DEFAULT_PAGE_SIZE,
            alias="pageSize",
            description=f"Items per page (maximum {MAX_PAGE_SIZE}).",
        ),
    ) -> None:
        self.page_number = min(page_number if page_number > 0 else 1, MAX_PAGE_NUMBER)
        self.page_size = min(page_size if page_size > 0 else DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE)


PagingParams = Annotated[Paging, Depends()]

SORT_BY_DESCRIPTION = "`<field>_asc` or `<field>_desc`. Allowed fields: {fields}."


def sort_description(*fields: str) -> str:
    return SORT_BY_DESCRIPTION.format(fields=", ".join(fields))


def contains_filter(stmt: Select, column: InstrumentedAttribute, value: str | None) -> Select:
    """Case-insensitive 'contains' filter; ``%`` and ``_`` in the text are matched literally."""
    if not value:
        return stmt
    return stmt.where(func.lower(column).contains(value.lower(), autoescape=True))


def apply_sort(
    stmt: Select,
    sort_by: str | None,
    sortable: dict[str, InstrumentedAttribute],
    default: InstrumentedAttribute,
    tiebreaker: InstrumentedAttribute,
) -> Select:
    """Order by ``<field>_asc|desc``; unknown values fall back to ``default`` ascending.

    ``tiebreaker`` (the primary key) keeps the order stable, so no row is repeated or skipped
    when the client walks through the pages.
    """
    column = default
    descending = False
    if sort_by and "_" in sort_by:
        field, _, direction = sort_by.rpartition("_")
        if field in sortable:
            column = sortable[field]
            descending = direction == "desc"
    ordering = column.desc() if descending else column.asc()
    return stmt.order_by(ordering, tiebreaker)


def paginate(db: Session, stmt: Select, paging: Paging) -> tuple[list, dict]:
    """Run ``stmt`` for one page. Returns the rows and the paging fields of the response."""
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    offset = (paging.page_number - 1) * paging.page_size
    rows = db.scalars(stmt.offset(offset).limit(paging.page_size)).all()
    page_info = {
        "total_count": total,
        "page_number": paging.page_number,
        "page_size": paging.page_size,
        "total_pages": ceil(total / paging.page_size),
    }
    return list(rows), page_info
