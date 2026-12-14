"""Shared test setup: isolated database, API client and small helper fixtures."""

import hashlib
import hmac
import json
import os
import tempfile
import time
from decimal import Decimal

# Must be set before `app` is imported: keeps the tests away from data/musicwebshop.db.
os.environ["JWT_SECRET"] = "test-secret-key-that-is-at-least-32-characters-long"
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(
    tempfile.mkdtemp(prefix="mws_test_"), "app.db"
)
os.environ["ENVIRONMENT"] = "development"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import entities  # noqa: E402,F401
from app.models.entities import Item, Role, User  # noqa: E402

STRONG_PASSWORD = "StrongPassword123!"


@pytest.fixture()
def session_factory():
    """In-memory SQLite with the same foreign-key enforcement as production."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.drop_all(engine)


@pytest.fixture()
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def register_customer(client):
    """register_customer(email) -> Authorization headers of a freshly registered customer."""

    def register(email="u@example.com", password="pw"):
        response = client.post(
            "/api/auth/register",
            json={
                "name": "U",
                "surname": "S",
                "address": "A",
                "phoneNumber": "1",
                "email": email,
                "password": password,
            },
        )
        return {"Authorization": "Bearer " + response.json()["token"]}

    return register


@pytest.fixture()
def create_item(session_factory):
    """create_item(**overrides) -> id of a new catalogue item (price 10.00, stock 5)."""

    def create(**overrides):
        values = {
            "name": "LP",
            "author": "A",
            "genre": "Rock",
            "type": "Vinil",
            "price": Decimal("10.00"),
            "stock": 5,
        }
        values.update(overrides)
        with session_factory() as db:
            item = Item(**values)
            db.add(item)
            db.commit()
            return item.id

    return create


@pytest.fixture()
def admin_headers(client, session_factory):
    """Authorization headers of an Admin created directly in the database."""
    with session_factory() as db:
        db.add(
            User(
                name="Ad",
                surname="Min",
                address="HQ",
                phone_number="1",
                email="admin@example.com",
                password=hash_password(STRONG_PASSWORD),
                role=Role.ADMIN,
            )
        )
        db.commit()
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": STRONG_PASSWORD},
    )
    return {"Authorization": "Bearer " + response.json()["token"]}


@pytest.fixture()
def stripe_webhook(monkeypatch):
    """Configure a webhook secret and return send(event_id, event_type, stripe_object)."""
    secret = "whsec_test"
    monkeypatch.setattr(settings, "stripe_webhook_secret", secret)

    def build_sender(client):
        def send(event_id, event_type, stripe_object):
            event_body = {
                "id": event_id,
                "object": "event",
                "api_version": "2020-08-27",
                "created": int(time.time()),
                "type": event_type,
                "livemode": False,
                "pending_webhooks": 1,
                "request": {"id": None, "idempotency_key": None},
                "data": {"object": stripe_object},
            }
            body = json.dumps(event_body)
            timestamp = int(time.time())
            signature = hmac.new(
                secret.encode(),
                f"{timestamp}.{body}".encode(),
                hashlib.sha256,
            ).hexdigest()
            return client.post(
                "/api/payments/webhook",
                content=body,
                headers={
                    "Stripe-Signature": f"t={timestamp},v1={signature}",
                    "Content-Type": "application/json",
                },
            )

        return send

    return build_sender


@pytest.fixture()
def checkout_session():
    """checkout_session(cart_id, payment_status) -> a minimal ``checkout.session`` Stripe object."""

    def build(cart_id, payment_status="paid"):
        return {
            "id": "cs_1",
            "object": "checkout.session",
            "client_reference_id": cart_id,
            "payment_status": payment_status,
            "payment_intent": "pi_1",
            "metadata": {"cartId": cart_id},
        }

    return build
