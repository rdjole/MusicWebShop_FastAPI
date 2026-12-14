"""User administration and profile access."""

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AdminUser, CurrentUser, DbSession
from app.api.lookups import ensure_own_account_or_admin, get_user_or_404
from app.api.pagination import (
    PagingParams,
    apply_sort,
    contains_filter,
    paginate,
    sort_description,
)
from app.api.responses import errors
from app.core.security import hash_password
from app.models.entities import Role, User
from app.schemas.schemas import UserCreate, UserOut, UserPage, UserUpdate

router = APIRouter(prefix="/users", tags=["Users"])

SORTABLE_COLUMNS = {
    "name": User.name,
    "surname": User.surname,
    "address": User.address,
}


def _email_in_use(db: Session, email: str, except_user_id: str | None = None) -> bool:
    stmt = select(User.id).where(func.lower(User.email) == email.lower())
    if except_user_id:
        stmt = stmt.where(User.id != except_user_id)
    return db.scalar(stmt) is not None


@router.get(
    "",
    response_model=UserPage,
    summary="List users",
    responses=errors(400, 401, 403),
)
def list_users(
    db: DbSession,
    _: AdminUser,
    paging: PagingParams,
    name: str | None = Query(None, description="First name contains."),
    surname: str | None = Query(None, description="Surname contains."),
    address: str | None = Query(None, description="Address contains."),
    phone_number: str | None = Query(None, alias="phoneNumber", description="Phone contains."),
    role_type: str | None = Query(
        None,
        alias="roleType",
        description="`employees` = employees and admins; anything else = customers.",
    ),
    sort_by: str | None = Query(
        None,
        alias="sortBy",
        description=sort_description(*SORTABLE_COLUMNS) + " Default: `name_asc`.",
    ),
) -> UserPage:
    """**Roles:** Admin. Deleted users are hidden."""
    stmt = select(User).where(User.is_deleted.is_(False))
    stmt = contains_filter(stmt, User.name, name)
    stmt = contains_filter(stmt, User.surname, surname)
    stmt = contains_filter(stmt, User.address, address)
    stmt = contains_filter(stmt, User.phone_number, phone_number)

    if role_type == "employees":
        stmt = stmt.where(User.role.in_([Role.EMPLOYEE, Role.ADMIN]))
    else:
        stmt = stmt.where(User.role == Role.CUSTOMER)

    stmt = apply_sort(stmt, sort_by, SORTABLE_COLUMNS, default=User.name, tiebreaker=User.id)
    rows, page_info = paginate(db, stmt, paging)
    return UserPage(items=[UserOut.model_validate(row) for row in rows], **page_info)


@router.post(
    "/employees",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    summary="Create an employee",
    responses=errors(400, 401, 403, 409),
)
def create_employee(data: UserCreate, db: DbSession, _: AdminUser) -> UserOut:
    """**Roles:** Admin."""
    if _email_in_use(db, data.email):
        raise HTTPException(409, "Email already exists")

    employee = User(
        **data.model_dump(exclude={"password"}),
        password=hash_password(data.password),
        role=Role.EMPLOYEE,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return UserOut.model_validate(employee)


@router.get(
    "/{user_id}",
    response_model=UserOut,
    summary="Get one user",
    responses=errors(401, 403, 404),
)
def get_user(user_id: str, db: DbSession, user: CurrentUser) -> UserOut:
    """**Roles:** Admin (any user) or Customer (own account only)."""
    ensure_own_account_or_admin(user, user_id)
    return UserOut.model_validate(get_user_or_404(db, user_id))


@router.put(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Update a user",
    responses=errors(400, 401, 403, 404, 409),
)
def update_user(user_id: str, data: UserUpdate, db: DbSession, user: CurrentUser) -> Response:
    """**Roles:** Admin (any user) or Customer (own account only).

    Send an empty `password` to keep the current one. The role cannot be changed here.
    """
    ensure_own_account_or_admin(user, user_id)
    target = get_user_or_404(db, user_id)
    if _email_in_use(db, data.email, except_user_id=user_id):
        raise HTTPException(409, "Email already exists")

    for field, value in data.model_dump(exclude={"password"}).items():
        setattr(target, field, value)
    if data.password and data.password.strip():
        target.password = hash_password(data.password)

    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a user (soft delete)",
    responses=errors(401, 403, 404, 409),
)
def delete_user(user_id: str, db: DbSession, _: AdminUser) -> Response:
    """**Roles:** Admin. Admin accounts cannot be deleted (409)."""
    target = get_user_or_404(db, user_id)
    if target.role == Role.ADMIN:
        raise HTTPException(409, "Admin accounts cannot be deleted")
    target.is_deleted = True
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
