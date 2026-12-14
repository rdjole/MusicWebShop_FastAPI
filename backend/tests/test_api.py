"""Basic API behaviour: registration, login, public catalogue, authorisation."""


def test_register_and_login(client):
    payload = {
        "name": "Ada",
        "surname": "Lovelace",
        "address": "1 Main St",
        "phoneNumber": "+381601234567",
        "email": "ada@example.com",
        "password": "StrongPassword123!",
    }
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "ada@example.com"
    assert "password" not in response.json()["user"]

    login = client.post(
        "/api/auth/login",
        json={"email": "ada@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    assert login.json()["token"]


def test_duplicate_registration_conflict(client):
    payload = {
        "name": "A",
        "surname": "B",
        "address": "C",
        "phoneNumber": "123",
        "email": "a@example.com",
        "password": "pass",
    }
    assert client.post("/api/auth/register", json=payload).status_code == 200
    assert client.post("/api/auth/register", json=payload).status_code == 409


def test_public_items_empty_and_pagination(client):
    response = client.get("/api/items?pageNumber=1&pageSize=10")
    assert response.status_code == 200
    assert response.json()["totalCount"] == 0


def test_auth_required_for_cart(client):
    assert client.get("/api/carts").status_code == 401


def test_customer_cannot_create_catalogue_item(client, register_customer):
    headers = register_customer("customer2@example.com")
    payload = {
        "name": "LP",
        "author": "Artist",
        "genre": "Rock",
        "type": "Vinyl",
        "price": "12.00",
        "stock": 1,
    }
    assert client.post("/api/items", headers=headers, json=payload).status_code == 403
