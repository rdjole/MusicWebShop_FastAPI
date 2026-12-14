"""Explicitly populate a local demo database (mirrors the seed data of the original .NET project).

Usage (from the ``backend`` folder):  python -m scripts.seed_demo

Item ``type`` values are labels used by the Angular filter/dialog: Vinil, CD, Kaseta.
Demo e-mails use example.com: the API validates e-mails strictly and rejects reserved TLDs such
as .test.
"""

from decimal import Decimal

from sqlalchemy import select

from app.core.security import hash_password
from app.db.database import Base, SessionLocal, engine
from app.models import entities  # noqa: F401 - registers the ORM tables
from app.models.entities import Item, Role, User

DEMO_PASSWORD = "DemoPass123!"

# name, surname, phone number, e-mail, role
USERS = [
    ("Korisnik", "Korisnikovic", "+38167123456", "customer@example.com", Role.CUSTOMER),
    ("Admin", "Adminovic", "+38167123123", "admin@example.com", Role.ADMIN),
    ("Zaposleni", "Zaposlenikovic", "+38169123123", "employee@example.com", Role.EMPLOYEE),
]

ITEMS = [
    {
        "name": "Mikroorganizmi",
        "author": "Rambo Amadeus",
        "year": 1996,
        "genre": "Experimental Rock",
        "type": "Vinil",
        "format": "12 inch",
        "label": "Komuna Records",
        "price": "2000.00",
        "stock": 6,
    },
    {
        "name": "Violator",
        "author": "Depeche Mode",
        "year": 1990,
        "genre": "Synthpop",
        "type": "Kaseta",
        "label": "Mute Records",
        "price": "1500.00",
        "stock": 4,
    },
    {
        "name": "Duke Ellington & John Coltrane",
        "author": "Duke Ellington, John Coltrane",
        "year": 1963,
        "genre": "Jazz",
        "type": "Vinil",
        "format": "LP",
        "label": "Impulse! Records",
        "price": "3500.00",
        "stock": 2,
    },
    {
        "name": "Don't happy, be worry",
        "author": "Rambo Amadeus",
        "year": 2000,
        "genre": "Experimental Rock",
        "type": "CD",
        "label": "Metropolis Records",
        "price": "1300.00",
        "stock": 5,
    },
    {
        "name": "Exodus",
        "author": "Bob Marley and the Wailers",
        "year": 1977,
        "genre": "Reggae",
        "type": "Vinil",
        "label": "Island Records",
        "price": "2500.00",
        "stock": 0,
    },
    {
        "name": "Mile vs Muzicka Industrija",
        "author": "Orkestar Mileta sa Cubure",
        "year": 2004,
        "genre": "Folk",
        "type": "CD",
        "label": "B92",
        "price": "1200.00",
        "stock": 6,
    },
    {
        "name": "The Fat of the Land",
        "author": "The Prodigy",
        "year": 1997,
        "genre": "Electronic",
        "type": "Kaseta",
        "label": "XL Recordings",
        "price": "1400.00",
        "stock": 7,
    },
]


def main() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)) or db.scalar(select(Item.id).limit(1)):
            raise SystemExit("Database is not empty; refusing to seed over existing records.")

        password_hash = hash_password(DEMO_PASSWORD)
        for name, surname, phone_number, email, role in USERS:
            db.add(
                User(
                    name=name,
                    surname=surname,
                    address="Demo address",
                    phone_number=phone_number,
                    email=email,
                    password=password_hash,
                    role=role,
                )
            )

        for values in ITEMS:
            db.add(Item(**{**values, "price": Decimal(values["price"])}))
        db.commit()

    print(f"Demo records created. All demo accounts use password: {DEMO_PASSWORD}")
    print(", ".join(user[3] for user in USERS))


if __name__ == "__main__":
    main()
