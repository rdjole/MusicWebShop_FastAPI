"""Regression tests for defects found while validating v0.1.0 (behaviour unchanged)."""

import pytest

from app.core.config import settings
from app.core.security import hash_password


def test_timestamps_are_utc_with_offset(client, register_customer):
    headers = register_customer()
    cart = client.post("/api/carts", headers=headers).json()
    fetched = client.get("/api/carts/" + cart["id"], headers=headers).json()
    for value in (cart["dateCreated"], fetched["dateCreated"]):
        assert value.endswith("+00:00") or value.endswith("Z")


def test_validation_detail_is_string_for_frontend(client):
    response = client.post("/api/auth/login", json={"email": "bad", "password": ""})
    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)
    assert response.json()["errors"]


def test_unknown_route_uses_problem_details(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["title"] == "Resource not found"


def test_filter_wildcards_are_literal(client, create_item):
    create_item(name="100% Hits")
    create_item(name="Other")
    assert client.get("/api/items?name=%25").json()["totalCount"] == 1
    assert client.get("/api/items?name=_").json()["totalCount"] == 0


def test_pagination_is_stable_and_complete(client, create_item):
    for _ in range(5):
        create_item(name="Same")
    seen = []
    for page in (1, 2, 3):
        response = client.get(f"/api/items?pageNumber={page}&pageSize=2")
        seen += [item["id"] for item in response.json()["items"]]
    assert len(seen) == 5
    assert len(set(seen)) == 5


def test_cannot_add_same_item_twice_and_stock_not_leaked(client, register_customer, create_item):
    headers = register_customer()
    item_id = create_item()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    body = {"itemId": item_id, "cartId": cart_id, "quantity": 2}

    assert client.post("/api/carts/cartItems", headers=headers, json=body).status_code == 201
    assert client.post("/api/carts/cartItems", headers=headers, json=body).status_code == 409
    assert client.get(f"/api/items/{item_id}/stock").json()["stock"] == 3


def test_cart_delete_restores_stock(client, register_customer, create_item):
    headers = register_customer()
    item_id = create_item()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    body = {"itemId": item_id, "cartId": cart_id, "quantity": 4}
    client.post("/api/carts/cartItems", headers=headers, json=body)

    assert client.delete("/api/carts/" + cart_id, headers=headers).status_code == 204
    assert client.get(f"/api/items/{item_id}/stock").json()["stock"] == 5


def test_customer_cannot_read_other_customers_cart(client, register_customer):
    owner = register_customer("a@example.com")
    stranger = register_customer("b@example.com")
    cart_id = client.post("/api/carts", headers=owner).json()["id"]
    assert client.get("/api/carts/" + cart_id, headers=stranger).status_code == 403


def test_stock_boundary_and_out_of_stock(client, register_customer, create_item):
    headers = register_customer()
    item_id = create_item(stock=2)
    cart_id = client.post("/api/carts", headers=headers).json()["id"]

    too_many = {"itemId": item_id, "cartId": cart_id, "quantity": 3}
    exactly_all = {"itemId": item_id, "cartId": cart_id, "quantity": 2}
    assert client.post("/api/carts/cartItems", headers=headers, json=too_many).status_code == 400
    assert client.post("/api/carts/cartItems", headers=headers, json=exactly_all).status_code == 201


def test_placeholder_jwt_secret_rejected():
    from app.core.config import Settings

    placeholder = "REPLACE_WITH_A_LONG_RANDOM_SECRET_AT_LEAST_32_CHARACTERS"
    with pytest.raises(RuntimeError):
        Settings(jwt_secret=placeholder).validate_jwt_secret()
    with pytest.raises(RuntimeError):
        Settings(jwt_secret="short").validate_jwt_secret()


def test_jwt_contains_claims_the_angular_client_decodes(client):
    import jwt

    response = client.post(
        "/api/auth/register",
        json={
            "name": "U",
            "surname": "S",
            "address": "A",
            "phoneNumber": "1",
            "email": "c@example.com",
            "password": "pw",
        },
    )
    payload = jwt.decode(response.json()["token"], options={"verify_signature": False})
    expected_claims = (
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier",
        "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
        "http://schemas.microsoft.com/ws/2008/06/identity/claims/role",
        "exp",
        "jti",
    )
    for claim in expected_claims:
        assert claim in payload


def test_bcrypt_net_style_2a_hash_verifies():
    import bcrypt

    from app.core.security import verify_password

    # BCrypt.Net emits $2a$11$... hashes (like the seed users of the .NET project).
    salt = bcrypt.gensalt(rounds=11, prefix=b"2a")
    hashed = bcrypt.hashpw(b"DemoPass123!", salt).decode()
    assert hashed.startswith("$2a$11$")
    assert verify_password("DemoPass123!", hashed)
    assert not verify_password("wrong", hashed)
    assert hash_password("x").startswith("$2")
    assert verify_password("x", hash_password("x"))


# ------------------------------------------------ Stripe webhook (real signature check)


def test_webhook_rejects_bad_signature(client, stripe_webhook):
    stripe_webhook(client)  # configures the webhook secret
    response = client.post(
        "/api/payments/webhook",
        content="{}",
        headers={"Stripe-Signature": "t=1,v1=bad"},
    )
    assert response.status_code == 400


def test_webhook_marks_paid_is_idempotent_and_expiry_cannot_unpay(
    client, register_customer, stripe_webhook, checkout_session
):
    send = stripe_webhook(client)
    headers = register_customer()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    paid_object = checkout_session(cart_id)

    assert send("evt_1", "checkout.session.completed", paid_object).status_code == 200
    status_url = "/api/payments/status/" + cart_id
    assert client.get(status_url, headers=headers).json()["status"] == "paid"

    repeated = send("evt_1", "checkout.session.completed", paid_object)
    assert repeated.json() == {"received": True}

    expired = send("evt_2", "checkout.session.expired", checkout_session(cart_id, "unpaid"))
    assert expired.status_code == 200
    assert client.get(status_url, headers=headers).json()["status"] == "paid"


def test_checkout_without_stripe_config_is_503(client, register_customer, create_item, monkeypatch):
    monkeypatch.setattr(settings, "stripe_secret_key", "")
    headers = register_customer()
    item_id = create_item()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    client.post(
        "/api/carts/cartItems",
        headers=headers,
        json={"itemId": item_id, "cartId": cart_id, "quantity": 1},
    )

    response = client.post(
        "/api/payments/create-checkout-session",
        headers=headers,
        json={
            "cartId": cart_id,
            "successUrl": "http://localhost:4200/checkout/success",
            "cancelUrl": "http://localhost:4200/checkout/cancel",
        },
    )
    assert response.status_code == 503


def test_seed_demo_accounts_can_log_in_and_filter_matches_ui(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import scripts.seed_demo as seed
    from app.db.database import Base, get_db
    from app.main import app

    engine = create_engine(f"sqlite:///{tmp_path}/seed.db")
    Base.metadata.create_all(engine)
    session_maker = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(seed, "engine", engine)
    monkeypatch.setattr(seed, "SessionLocal", session_maker)
    seed.main()

    def override_get_db():
        db = session_maker()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            for email in ("customer@example.com", "admin@example.com", "employee@example.com"):
                login = client.post(
                    "/api/auth/login",
                    json={"email": email, "password": seed.DEMO_PASSWORD},
                )
                assert login.status_code == 200
            assert client.get("/api/items?type=Vinil").json()["totalCount"] == 3
    finally:
        app.dependency_overrides.clear()
