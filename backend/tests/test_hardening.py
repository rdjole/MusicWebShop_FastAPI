"""Tests for the defects fixed in v0.1.3, plus related guard rails (token handling, limits)."""

import pytest
import stripe

from app.core.config import Settings, settings
from app.main import app
from scripts.run_server import build_uvicorn_options

REGISTER_BODY = {
    "name": "U",
    "surname": "S",
    "address": "A",
    "phoneNumber": "1",
    "email": "u@example.com",
    "password": "pw",
}


def _status(client, headers, cart_id):
    return client.get("/api/payments/status/" + cart_id, headers=headers).json()["status"]


# ------------------------------------------------------------------ webhook: paid is final


@pytest.mark.parametrize(
    ("event_type", "payment_status"),
    [
        ("checkout.session.completed", "unpaid"),
        ("checkout.session.async_payment_failed", "unpaid"),
        ("checkout.session.expired", "unpaid"),
    ],
)
def test_late_events_never_unpay_a_paid_cart(
    client, register_customer, stripe_webhook, checkout_session, event_type, payment_status
):
    send = stripe_webhook(client)
    headers = register_customer()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]

    send("evt_paid", "checkout.session.completed", checkout_session(cart_id, "paid"))
    send("evt_late", event_type, checkout_session(cart_id, payment_status))

    assert _status(client, headers, cart_id) == "paid"


def test_payment_intent_failed_event_reaches_the_cart_through_metadata(
    client, register_customer, stripe_webhook
):
    send = stripe_webhook(client)
    headers = register_customer()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    payment_intent = {"id": "pi_9", "object": "payment_intent", "metadata": {"cartId": cart_id}}

    assert send("evt_pi", "payment_intent.payment_failed", payment_intent).status_code == 200
    assert _status(client, headers, cart_id) == "failed"


def test_failed_cart_can_still_become_paid_after_retry(
    client, register_customer, stripe_webhook, checkout_session
):
    send = stripe_webhook(client)
    headers = register_customer()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]

    send("evt_1", "checkout.session.async_payment_failed", checkout_session(cart_id, "unpaid"))
    assert _status(client, headers, cart_id) == "failed"
    send("evt_2", "checkout.session.completed", checkout_session(cart_id, "paid"))
    assert _status(client, headers, cart_id) == "paid"


# ------------------------------------------------------------------ checkout


@pytest.fixture()
def cart_ready_for_checkout(client, register_customer, create_item, monkeypatch):
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_dummy")
    headers = register_customer()
    item_id = create_item()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    client.post(
        "/api/carts/cartItems",
        headers=headers,
        json={"itemId": item_id, "cartId": cart_id, "quantity": 2},
    )
    return headers, cart_id


def _checkout(client, headers, cart_id, success_url, cancel_url):
    return client.post(
        "/api/payments/create-checkout-session",
        headers=headers,
        json={"cartId": cart_id, "successUrl": success_url, "cancelUrl": cancel_url},
    )


def test_checkout_sends_cart_metadata_to_stripe_and_returns_session(
    client, cart_ready_for_checkout, monkeypatch
):
    headers, cart_id = cart_ready_for_checkout
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return stripe.checkout.Session.construct_from(
            {"id": "cs_test_1", "url": "https://checkout.stripe.com/pay/cs_test_1"},
            "sk_test_dummy",
        )

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(fake_create))

    response = _checkout(
        client,
        headers,
        cart_id,
        "http://localhost:4200/checkout/success?session_id={CHECKOUT_SESSION_ID}",
        "http://localhost:4200/checkout/cancel",
    )

    assert response.status_code == 200
    assert response.json() == {
        "sessionId": "cs_test_1",
        "sessionUrl": "https://checkout.stripe.com/pay/cs_test_1",
    }
    assert captured["payment_intent_data"]["metadata"]["cartId"] == cart_id
    assert captured["client_reference_id"] == cart_id
    assert captured["line_items"][0]["price_data"]["unit_amount"] == 1000
    assert captured["line_items"][0]["quantity"] == 2
    assert _status(client, headers, cart_id) == "pending"


def test_checkout_rejects_redirect_to_foreign_origin(client, cart_ready_for_checkout):
    headers, cart_id = cart_ready_for_checkout
    response = _checkout(
        client,
        headers,
        cart_id,
        "https://evil.example.org/phish",
        "http://localhost:4200/checkout/cancel",
    )
    assert response.status_code == 400


def test_stripe_failure_becomes_502_not_500(client, cart_ready_for_checkout, monkeypatch):
    headers, cart_id = cart_ready_for_checkout

    def failing_create(**_kwargs):
        raise stripe.APIConnectionError("network down")

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(failing_create))
    response = _checkout(
        client,
        headers,
        cart_id,
        "http://localhost:4200/checkout/success",
        "http://localhost:4200/checkout/cancel",
    )
    assert response.status_code == 502


# ------------------------------------------------------------------ passwords


def test_password_longer_than_72_bytes_is_rejected_on_register(client):
    too_long = {**REGISTER_BODY, "password": "p" * 73}
    assert client.post("/api/auth/register", json=too_long).status_code == 400

    exactly_72 = {**REGISTER_BODY, "password": "p" * 72}
    assert client.post("/api/auth/register", json=exactly_72).status_code == 200


def test_72_byte_limit_counts_bytes_not_characters(client):
    two_bytes_per_character = {**REGISTER_BODY, "password": "š" * 37}  # 74 bytes
    assert client.post("/api/auth/register", json=two_bytes_per_character).status_code == 400


def test_whitespace_only_password_on_update_keeps_old_password(client, admin_headers):
    created = client.post(
        "/api/auth/register",
        json={**REGISTER_BODY, "email": "keep@example.com", "password": "original-pw"},
    )
    token = {"Authorization": "Bearer " + created.json()["token"]}
    user_id = client.get("/api/users?pageSize=100", headers=admin_headers).json()["items"][0]["id"]

    update = {
        "name": "U",
        "surname": "S",
        "address": "A",
        "phoneNumber": "1",
        "email": "keep@example.com",
        "password": "   ",
    }
    assert client.put(f"/api/users/{user_id}", headers=token, json=update).status_code == 204

    login = client.post(
        "/api/auth/login",
        json={"email": "keep@example.com", "password": "original-pw"},
    )
    assert login.status_code == 200


def test_emails_are_stored_lowercase_and_unique_ignoring_case(client):
    first = client.post("/api/auth/register", json={**REGISTER_BODY, "email": "Ada@Example.com"})
    assert first.json()["user"]["email"] == "ada@example.com"

    duplicate = client.post(
        "/api/auth/register", json={**REGISTER_BODY, "email": "ADA@example.com"}
    )
    assert duplicate.status_code == 409

    login = client.post("/api/auth/login", json={"email": "ADA@EXAMPLE.COM", "password": "pw"})
    assert login.status_code == 200


# ------------------------------------------------------------------ out-of-range input


def test_huge_quantity_is_a_400_not_a_500(client, register_customer, create_item):
    headers = register_customer()
    item_id = create_item()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    body = {"itemId": item_id, "cartId": cart_id, "quantity": 10**30}
    assert client.post("/api/carts/cartItems", headers=headers, json=body).status_code == 400


def test_page_size_is_capped_and_huge_numbers_do_not_crash(client):
    response = client.get("/api/items?pageSize=1000000000")
    assert response.status_code == 200
    assert response.json()["pageSize"] == 100

    assert client.get("/api/items?pageNumber=" + str(10**30)).status_code == 200


def test_non_positive_paging_falls_back_to_defaults(client):
    body = client.get("/api/items?pageNumber=-4&pageSize=0").json()
    assert body["pageNumber"] == 1
    assert body["pageSize"] == 10


def test_price_with_more_than_two_decimals_is_rejected(client, admin_headers):
    item = {"name": "X", "author": "Y", "genre": "G", "type": "CD", "price": "10.999", "stock": 1}
    assert client.post("/api/items", headers=admin_headers, json=item).status_code == 400

    item["price"] = "10.99"
    assert client.post("/api/items", headers=admin_headers, json=item).status_code == 201


def test_prices_are_json_numbers_not_strings(client, create_item):
    item_id = create_item()
    price = client.get(f"/api/items/{item_id}").json()["price"]
    assert isinstance(price, float)


# ------------------------------------------------------------------ authentication details


def test_401_carries_www_authenticate_header(client):
    response = client.get("/api/carts")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_garbage_and_expired_tokens_are_401(client):
    garbage = {"Authorization": "Bearer not-a-jwt"}
    assert client.get("/api/carts/any", headers=garbage).status_code == 401


def test_token_without_expiry_is_rejected(client):
    import jwt

    forged = jwt.encode({"nameid": "someone"}, settings.jwt_secret, algorithm="HS256")
    response = client.get("/api/carts/any", headers={"Authorization": "Bearer " + forged})
    assert response.status_code == 401


def test_deleted_user_token_stops_working(client, admin_headers):
    created = client.post("/api/auth/register", json=REGISTER_BODY)
    token = {"Authorization": "Bearer " + created.json()["token"]}
    customer = client.get("/api/users", headers=admin_headers).json()["items"][0]

    assert client.delete(f"/api/users/{customer['id']}", headers=admin_headers).status_code == 204
    assert client.get("/api/carts/active", headers=token).status_code == 401


# ------------------------------------------------------------------ 500 handling and CORS


def test_server_error_response_still_carries_cors_headers(client):
    def boom():
        raise RuntimeError("kaboom")

    app.add_api_route("/__boom", boom, include_in_schema=False)
    try:
        allowed = client.get("/__boom", headers={"Origin": "http://localhost:4200"})
        foreign = client.get("/__boom", headers={"Origin": "https://evil.example.org"})
    finally:
        app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/__boom"]

    assert allowed.status_code == 500
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:4200"
    assert "access-control-allow-origin" not in foreign.headers


# ------------------------------------------------ configuration and HTTPS start-up


def test_environment_name_is_case_insensitive():
    assert Settings(environment="Development").is_development is True
    assert Settings(environment=" PRODUCTION ").is_development is False


def test_run_server_options_without_https():
    options = build_uvicorn_options(Settings(ssl_certfile="", ssl_keyfile=""))
    assert "ssl_certfile" not in options
    assert options["port"] == 7025


def test_run_server_options_with_https(tmp_path):
    certificate = tmp_path / "localhost.crt"
    key = tmp_path / "localhost.key"
    certificate.write_text("cert")
    key.write_text("key")

    config = Settings(ssl_certfile=str(certificate), ssl_keyfile=str(key))
    options = build_uvicorn_options(config)

    assert options["ssl_certfile"] == str(certificate)
    assert options["ssl_keyfile"] == str(key)
    assert config.base_url == "https://127.0.0.1:7025"


def test_incomplete_or_missing_tls_files_fail_with_a_clear_message(tmp_path):
    with pytest.raises(RuntimeError, match="both"):
        build_uvicorn_options(Settings(ssl_certfile="only-a-cert.crt", ssl_keyfile=""))
    with pytest.raises(RuntimeError, match="existing file"):
        build_uvicorn_options(
            Settings(ssl_certfile=str(tmp_path / "x.crt"), ssl_keyfile=str(tmp_path / "x.key"))
        )


# ------------------------------------------------ stock reservation (atomic SQL)


def test_reserve_stock_never_oversells_and_release_restores(session_factory, create_item):
    from app.models.entities import Item
    from app.services.inventory import release_stock, reserve_stock

    item_id = create_item(stock=5)
    with session_factory() as db:
        assert reserve_stock(db, item_id, 3) is True
        assert reserve_stock(db, item_id, 3) is False  # only 2 left: refused, nothing taken
        db.commit()
        assert db.get(Item, item_id).stock == 2

        release_stock(db, item_id, 3)
        db.commit()
        db.expire_all()
        assert db.get(Item, item_id).stock == 5
