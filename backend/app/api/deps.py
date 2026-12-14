"""Reusable dependency aliases, so route signatures stay short and readable."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.security import current_user, require_roles
from app.db.database import get_db
from app.models.entities import Role, User

DbSession = Annotated[Session, Depends(get_db)]

# Any authenticated user (ownership is checked inside the route).
CurrentUser = Annotated[User, Depends(current_user)]

AdminUser = Annotated[User, Depends(require_roles(Role.ADMIN))]
StaffUser = Annotated[User, Depends(require_roles(Role.ADMIN, Role.EMPLOYEE))]
CustomerUser = Annotated[User, Depends(require_roles(Role.CUSTOMER))]
