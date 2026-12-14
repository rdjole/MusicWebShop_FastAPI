"""Regression tests for behaviour that must stay the same as in the .NET API."""

from decimal import Decimal


def test_health_endpoint_regression(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_invalid_login_keeps_legacy_404_regression(client):
    response = client.post(
        "/api/auth/login",
        json={"email": "missing@example.com", "password": "bad"},
    )
    assert response.status_code == 404


def test_customer_cart_stock_lifecycle(client, register_customer, create_item):
    item_id = create_item(name="Test LP", price=Decimal("10.00"), stock=5)
    headers = register_customer("cart@example.com", "TestPassword123!")

    cart = client.post("/api/carts", headers=headers)
    assert cart.status_code == 201
    cart_id = cart.json()["id"]

    line = client.post(
        "/api/carts/cartItems",
        headers=headers,
        json={"itemId": item_id, "cartId": cart_id, "quantity": 2},
    )
    assert line.status_code == 201
    assert line.json()["totalPrice"] == 20.0
    line_url = "/api/carts/cartItems/" + line.json()["id"]
    stock_url = f"/api/items/{item_id}/stock"
    assert client.get(stock_url).json()["stock"] == 3

    update = client.put(line_url, headers=headers, json={"itemId": item_id, "quantity": 3})
    assert update.status_code == 204
    assert client.get(stock_url).json()["stock"] == 2

    insufficient = client.put(line_url, headers=headers, json={"itemId": item_id, "quantity": 6})
    assert insufficient.status_code == 400

    assert client.delete(line_url, headers=headers).status_code == 204
    assert client.get(stock_url).json()["stock"] == 5


def test_final_project_defaults_use_port_7025_and_new_name():
    from app.core.config import Settings

    config = Settings(jwt_secret="test-secret-key-that-is-at-least-32-characters-long")
    assert config.app_name == "MusicWebShop_FastAPI"
    assert config.port == 7025
    assert config.host == "127.0.0.1"
    assert config.https_enabled is False


def test_https_requires_both_certificate_and_key():
    from app.core.config import Settings

    assert Settings(ssl_certfile="localhost.crt", ssl_keyfile="").https_enabled is False
    assert Settings(ssl_certfile="localhost.crt", ssl_keyfile="localhost.key").https_enabled is True


def test_database_default_path_is_preserved_for_upgrade_compatibility(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("DATABASE_URL", raising=False)
    config = Settings(_env_file=None)
    assert config.database_url == "sqlite:///./data/musicwebshop.db"
