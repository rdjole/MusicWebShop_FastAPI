"""Registration and login."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from app.api.deps import DbSession
from app.api.responses import errors
from app.core.security import (
    create_token,
    hash_password,
    verify_password,
    waste_password_check_time,
)
from app.models.entities import Role, User
from app.schemas.schemas import AuthResponse, AuthUserData, Login, UserCreate

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _auth_response(user: User) -> AuthResponse:
    token, expires_at = create_token(user)
    return AuthResponse(
        token=token,
        expiration=expires_at,
        user=AuthUserData(name=user.name, email=user.email),
    )


@router.post(
    "/register",
    response_model=AuthResponse,
    summary="Register a new customer",
    responses=errors(400, 409),
)
def register(data: UserCreate, db: DbSession) -> AuthResponse:
    """Create a customer account and sign it in.

    The new user always gets the `Customer` role. Passwords can be at most 72 bytes long.
    """
    email_taken = db.scalar(select(User.id).where(func.lower(User.email) == data.email))
    if email_taken:
        raise HTTPException(409, "Korisnik sa datim email-om vec postoji")

    user = User(
        **data.model_dump(exclude={"password"}),
        password=hash_password(data.password),
        role=Role.CUSTOMER,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _auth_response(user)


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="Log in and get a JWT",
    responses=errors(400, 404),
)
def login(data: Login, db: DbSession) -> AuthResponse:
    """Exchange e-mail and password for a JWT valid for 30 minutes (configurable).

    Wrong e-mail and wrong password both return **404**, exactly like the original .NET API.
    """
    user = db.scalar(select(User).where(func.lower(User.email) == data.email.lower()))
    if user is None or user.is_deleted:
        waste_password_check_time(data.password)
        raise HTTPException(404, "Pogresan email i/ili password")
    if not verify_password(data.password, user.password):
        raise HTTPException(404, "Pogresan email i/ili password")
    return _auth_response(user)
