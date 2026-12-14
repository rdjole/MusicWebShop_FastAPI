"""Password hashing, JWT creation and the authentication/authorisation dependencies."""

import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from argon2 import PasswordHasher
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db
from app.models.entities import User

# bcrypt only looks at the first 72 bytes of a password; longer input is rejected by the schemas
# so that two different passwords can never be treated as the same one.
MAX_PASSWORD_BYTES = 72

BCRYPT_ROUNDS = 11  # same cost factor as BCrypt.Net's default in the .NET project

# Claim names that the Angular client decodes (they are the ASP.NET Core claim URIs).
CLAIM_EMAIL = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"
CLAIM_ROLE = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"
CLAIM_USER_ID = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier"

# Verified when the e-mail is unknown so that "no such user" and "wrong password" take a
# similar amount of time (prevents account discovery through response timing).
_TIMING_EQUALISATION_HASH = "$2b$11$fY.PirINYO9D76aaV77dB.A.2pBT/ZcaSqjpvoVFqWzOVSEAvMtb6"

# Hashes with this prefix were produced by an early build that ran without bcrypt installed.
# They can still be verified, but new passwords are always hashed with bcrypt.
_LEGACY_ARGON2_PREFIX = "argon2$"
_legacy_argon2 = PasswordHasher()

bearer_scheme = HTTPBearer(auto_error=False, description="JWT returned by `POST /api/auth/login`.")


# ---------------------------------------------------------------------- passwords


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    return bcrypt.hashpw(password.encode(), salt).decode()


def verify_password(password: str, hashed: str) -> bool:
    """Return True when ``password`` matches ``hashed``; never raises."""
    try:
        if hashed.startswith(_LEGACY_ARGON2_PREFIX):
            return _legacy_argon2.verify(hashed[len(_LEGACY_ARGON2_PREFIX) :], password)
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except Exception:
        return False


def waste_password_check_time(password: str) -> None:
    """Spend roughly the time of a real password check (used for unknown e-mail addresses)."""
    verify_password(password, _TIMING_EQUALISATION_HASH)


# ---------------------------------------------------------------------- tokens


def create_token(user: User) -> tuple[str, datetime]:
    """Create a signed JWT for ``user`` and return it together with its expiry time."""
    settings.validate_jwt_secret()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "email": user.email,
        "role": user.role,
        "nameid": user.id,
        CLAIM_EMAIL: user.email,
        CLAIM_ROLE: user.role,
        CLAIM_USER_ID: user.id,
        "jti": str(uuid.uuid4()),
        "exp": expires_at,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    return token, expires_at


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


# ---------------------------------------------------------------------- dependencies


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the authenticated, non-deleted user from the ``Authorization: Bearer`` header."""
    if credentials is None:
        raise _unauthorized("Not authenticated")

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"require": ["exp"]},
        )
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid or expired token")

    user_id = payload.get("nameid") or payload.get(CLAIM_USER_ID)
    user = db.get(User, user_id) if user_id else None
    if user is None or user.is_deleted:
        raise _unauthorized("Invalid user")
    return user


def require_roles(*roles: str):
    """Build a dependency that admits only users with one of ``roles`` (HTTP 403 otherwise)."""

    def dependency(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Forbidden")
        return user

    return dependency
