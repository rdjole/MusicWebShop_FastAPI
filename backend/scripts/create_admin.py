"""Create the first Admin account interactively.

Usage (from the ``backend`` folder):  python -m scripts.create_admin
"""

import getpass

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, select

from app.core.security import MAX_PASSWORD_BYTES, hash_password
from app.db.database import Base, SessionLocal, engine
from app.models import entities  # noqa: F401 - registers the ORM tables
from app.models.entities import Role, User

MIN_PASSWORD_LENGTH = 10


def _ask(prompt: str, max_length: int) -> str:
    value = input(prompt).strip()
    if not value or len(value) > max_length:
        raise SystemExit(f"Value is required and must be at most {max_length} characters.")
    return value


def _ask_email() -> str:
    try:
        email = TypeAdapter(EmailStr).validate_python(input("Email: ").strip())
    except ValidationError:
        raise SystemExit("Invalid e-mail address.")
    return str(email).lower()


def _ask_password() -> str:
    password = getpass.getpass("Admin password: ")
    if getpass.getpass("Repeat password: ") != password:
        raise SystemExit("The two passwords are not the same.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"Use a password of at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise SystemExit(f"Password must be at most {MAX_PASSWORD_BYTES} bytes (BCrypt limit).")
    return password


def main() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        active_admin = select(User.id).where(User.role == Role.ADMIN, User.is_deleted.is_(False))
        if db.scalar(active_admin):
            raise SystemExit("An active Admin already exists. Refusing to create another.")

        name = _ask("First name: ", 50)
        surname = _ask("Surname: ", 100)
        address = _ask("Address: ", 255)
        phone_number = _ask("Phone number (max 13 chars): ", 13)
        email = _ask_email()
        password = _ask_password()

        if db.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise SystemExit("Email already exists.")

        db.add(
            User(
                name=name,
                surname=surname,
                address=address,
                phone_number=phone_number,
                email=email,
                password=hash_password(password),
                role=Role.ADMIN,
            )
        )
        db.commit()
        print(f"Admin account created: {email}")


if __name__ == "__main__":
    main()
