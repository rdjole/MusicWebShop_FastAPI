"""Staff/admin endpoints, list filters and sorting, and the create_admin script."""

from datetime import datetime, timedelta, timezone

import pytest

from app.api.routes.carts import _parse_date
from tests.test_hardening import REGISTER_BODY


@pytest.fixture()
def employee_headers(client, admin_headers):
    body = {**REGISTER_BODY, "email": "emp@example.com", "password": "employee-pw"}
    assert client.post("/api/users/employees", headers=admin_headers, json=body).status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"email": "emp@example.com", "password": "employee-pw"},
    )
    return {"Authorization": "Bearer " + login.json()["token"]}


def _add_line(client, headers, cart_id, item_id, quantity=1):
    body = {"itemId": item_id, "cartId": cart_id, "quantity": quantity}
    return client.post("/api/carts/cartItems", headers=headers, json=body)


# ------------------------------------------------------------------ carts


def test_cart_list_is_staff_only(client, register_customer, admin_headers, employee_headers):
    customer = register_customer()
    assert client.get("/api/carts", headers=customer).status_code == 403
    assert client.get("/api/carts", headers=admin_headers).status_code == 200
    assert client.get("/api/carts", headers=employee_headers).status_code == 200


def test_cart_list_filters_and_sorting(client, register_customer, admin_headers, create_item):
    first = register_customer("first@example.com")
    second = register_customer("second@example.com")
    first_cart = client.post("/api/carts", headers=first).json()
    second_cart = client.post("/api/carts", headers=second).json()
    _add_line(client, first, first_cart["id"], create_item(), quantity=2)

    everything = client.get("/api/carts", headers=admin_headers).json()
    assert everything["totalCount"] == 2
    assert everything["items"][0]["items"] or everything["items"][1]["items"]

    only_first = client.get(
        f"/api/carts?customerId={first_cart['customerId']}", headers=admin_headers
    ).json()
    assert [c["id"] for c in only_first["items"]] == [first_cart["id"]]

    none_paid = client.get("/api/carts?paymentStatus=paid", headers=admin_headers).json()
    assert none_paid["totalCount"] == 0

    oldest_first = client.get("/api/carts?sortBy=date_asc", headers=admin_headers).json()
    newest_first = client.get("/api/carts?sortBy=date_desc", headers=admin_headers).json()
    assert oldest_first["items"][0]["id"] == first_cart["id"]
    assert newest_first["items"][0]["id"] == second_cart["id"]


def test_cart_list_date_filter(client, register_customer, admin_headers):
    client.post("/api/carts", headers=register_customer())
    today = datetime.now(timezone.utc).date()
    other_day = today - timedelta(days=3)

    assert client.get(f"/api/carts?date={today}", headers=admin_headers).json()["totalCount"] == 1
    assert (
        client.get(f"/api/carts?date={other_day}", headers=admin_headers).json()["totalCount"] == 0
    )
    assert client.get("/api/carts?date=garbage", headers=admin_headers).json()["totalCount"] == 1


def test_parse_date_handles_offsets_and_garbage():
    assert _parse_date("2026-12-08") == "2026-12-08"
    assert _parse_date("2026-12-08T23:30:00-02:00") == "2026-12-09"  # converted to UTC
    assert _parse_date("2026-12-08T10:00:00Z") == "2026-12-08"
    assert _parse_date("not a date") is None


def test_active_cart_is_newest_pending_and_404_when_none(client, register_customer):
    headers = register_customer()
    assert client.get("/api/carts/active", headers=headers).status_code == 404

    client.post("/api/carts", headers=headers)
    newest = client.post("/api/carts", headers=headers).json()
    assert client.get("/api/carts/active", headers=headers).json()["id"] == newest["id"]


def test_paid_cart_cannot_be_changed(
    client, register_customer, create_item, stripe_webhook, checkout_session
):
    send = stripe_webhook(client)
    headers = register_customer()
    item_id = create_item()
    cart_id = client.post("/api/carts", headers=headers).json()["id"]
    line_id = _add_line(client, headers, cart_id, item_id).json()["id"]
    send("evt_paid", "checkout.session.completed", checkout_session(cart_id))

    assert _add_line(client, headers, cart_id, create_item(name="Other")).status_code == 409
    line_url = "/api/carts/cartItems/" + line_id
    assert client.delete(line_url, headers=headers).status_code == 409
    assert client.delete("/api/carts/" + cart_id, headers=headers).status_code == 409


def test_cart_line_belongs_to_its_customer(client, register_customer, create_item):
    owner = register_customer("owner@example.com")
    stranger = register_customer("stranger@example.com")
    cart_id = client.post("/api/carts", headers=owner).json()["id"]
    line_id = _add_line(client, owner, cart_id, create_item()).json()["id"]
    line_url = "/api/carts/cartItems/" + line_id

    assert client.get(line_url, headers=owner).status_code == 200
    assert client.get(line_url, headers=stranger).status_code == 403
    assert (
        client.put(line_url, headers=stranger, json={"itemId": "x", "quantity": 1}).status_code
        == 403
    )
    assert client.delete(line_url, headers=stranger).status_code == 403
    assert client.get("/api/carts/cartItems/missing", headers=owner).status_code == 404


def test_checkout_of_empty_or_foreign_cart_is_refused(client, register_customer, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_dummy")
    owner = register_customer("owner@example.com")
    stranger = register_customer("stranger@example.com")
    cart_id = client.post("/api/carts", headers=owner).json()["id"]
    body = {
        "cartId": cart_id,
        "successUrl": "http://localhost:4200/ok",
        "cancelUrl": "http://localhost:4200/no",
    }
    url = "/api/payments/create-checkout-session"

    assert client.post(url, headers=owner, json=body).status_code == 409  # empty cart
    assert client.post(url, headers=stranger, json=body).status_code == 403


# ------------------------------------------------------------------ items


def test_staff_can_update_and_delete_items(client, create_item, employee_headers):
    item_id = create_item()
    changed = {
        "name": "New",
        "author": "A",
        "genre": "G",
        "type": "CD",
        "price": "7.50",
        "stock": 9,
    }

    assert (
        client.put(f"/api/items/{item_id}", headers=employee_headers, json=changed).status_code
        == 204
    )
    fetched = client.get(f"/api/items/{item_id}").json()
    assert (fetched["name"], fetched["price"], fetched["stock"]) == ("New", 7.5, 9)

    assert client.delete(f"/api/items/{item_id}", headers=employee_headers).status_code == 204
    assert client.get(f"/api/items/{item_id}").status_code == 404
    assert client.get(f"/api/items/{item_id}/stock").status_code == 404
    assert (
        client.put(f"/api/items/{item_id}", headers=employee_headers, json=changed).status_code
        == 404
    )
    assert client.delete(f"/api/items/{item_id}", headers=employee_headers).status_code == 404


def test_item_update_and_delete_need_staff_role(client, create_item, register_customer):
    item_id = create_item()
    customer = register_customer()
    changed = {"name": "N", "author": "A", "genre": "G", "type": "CD", "price": 1, "stock": 1}
    assert client.put(f"/api/items/{item_id}", headers=customer, json=changed).status_code == 403
    assert client.delete(f"/api/items/{item_id}", headers=customer).status_code == 403
    assert client.delete(f"/api/items/{item_id}").status_code == 401


def test_item_sorting_and_year_filter(client, create_item):
    create_item(name="Cheap", price=1, year=1990)
    create_item(name="Pricey", price=99, year=2001)
    create_item(name="Middle", price=50, year=None)

    def names(query):
        return [i["name"] for i in client.get("/api/items?" + query).json()["items"]]

    assert names("sortBy=price_asc") == ["Cheap", "Middle", "Pricey"]
    assert names("sortBy=price_desc") == ["Pricey", "Middle", "Cheap"]
    assert names("sortBy=name_desc") == ["Pricey", "Middle", "Cheap"]
    assert names("year=2001") == ["Pricey"]
    assert len(names("year=abc")) == 3  # an unparsable year is ignored
    assert len(names("sortBy=unknown_asc")) == 3  # an unknown sort field falls back to the default


# ------------------------------------------------------------------ users


def test_user_lists_separate_customers_from_staff(client, register_customer, admin_headers):
    register_customer("c1@example.com")
    register_customer("c2@example.com")

    customers = client.get("/api/users", headers=admin_headers).json()
    staff = client.get("/api/users?roleType=employees", headers=admin_headers).json()
    assert customers["totalCount"] == 2
    assert {u["role"] for u in staff["items"]} == {"Admin"}

    only_c2 = client.get("/api/users?name=U&sortBy=name_desc&pageSize=1", headers=admin_headers)
    assert only_c2.json()["totalPages"] == 2


def test_only_admin_manages_users(client, register_customer, employee_headers):
    customer = register_customer()
    assert client.get("/api/users", headers=customer).status_code == 403
    assert client.get("/api/users", headers=employee_headers).status_code == 403
    body = {**REGISTER_BODY, "email": "new@example.com"}
    assert client.post("/api/users/employees", headers=customer, json=body).status_code == 403


def test_employee_creation_rejects_duplicate_email(client, admin_headers):
    body = {**REGISTER_BODY, "email": "dup@example.com"}
    assert client.post("/api/users/employees", headers=admin_headers, json=body).status_code == 201
    assert client.post("/api/users/employees", headers=admin_headers, json=body).status_code == 409


def test_customer_reads_and_edits_only_own_account(client, register_customer, admin_headers):
    mine = register_customer("mine@example.com")
    register_customer("theirs@example.com")
    users = {
        u["email"]: u["id"] for u in client.get("/api/users", headers=admin_headers).json()["items"]
    }
    update = {**REGISTER_BODY, "email": "mine@example.com", "name": "Renamed"}

    assert client.get(f"/api/users/{users['mine@example.com']}", headers=mine).status_code == 200
    assert client.get(f"/api/users/{users['theirs@example.com']}", headers=mine).status_code == 403
    assert (
        client.put(
            f"/api/users/{users['theirs@example.com']}", headers=mine, json=update
        ).status_code
        == 403
    )
    assert (
        client.put(f"/api/users/{users['mine@example.com']}", headers=mine, json=update).status_code
        == 204
    )
    assert (
        client.get(f"/api/users/{users['mine@example.com']}", headers=mine).json()["name"]
        == "Renamed"
    )


def test_user_update_cannot_take_another_users_email(client, register_customer, admin_headers):
    register_customer("one@example.com")
    register_customer("two@example.com")
    users = {
        u["email"]: u["id"] for u in client.get("/api/users", headers=admin_headers).json()["items"]
    }
    stolen = {**REGISTER_BODY, "email": "two@example.com"}
    response = client.put(
        f"/api/users/{users['one@example.com']}", headers=admin_headers, json=stolen
    )
    assert response.status_code == 409


def test_admin_deletes_customer_but_not_admin(client, register_customer, admin_headers):
    register_customer("gone@example.com")
    customer_id = client.get("/api/users", headers=admin_headers).json()["items"][0]["id"]
    admin_id = client.get("/api/users?roleType=employees", headers=admin_headers).json()["items"][
        0
    ]["id"]

    assert client.delete(f"/api/users/{admin_id}", headers=admin_headers).status_code == 409
    assert client.delete(f"/api/users/{customer_id}", headers=admin_headers).status_code == 204
    assert client.get(f"/api/users/{customer_id}", headers=admin_headers).status_code == 404
    assert client.get("/api/users", headers=admin_headers).json()["totalCount"] == 0
    login = client.post("/api/auth/login", json={"email": "gone@example.com", "password": "pw"})
    assert login.status_code == 404


# ------------------------------------------------------------------ create_admin script


@pytest.fixture()
def create_admin_script(tmp_path, monkeypatch):
    import builtins
    import getpass

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import scripts.create_admin as script
    from app.db.database import Base

    engine = create_engine(f"sqlite:///{tmp_path}/admin.db")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(script, "engine", engine)
    monkeypatch.setattr(script, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))

    def run(answers, passwords):
        typed = iter(answers)
        secret = iter(passwords)
        monkeypatch.setattr(builtins, "input", lambda _prompt="": next(typed))
        monkeypatch.setattr(getpass, "getpass", lambda _prompt="": next(secret))
        script.main()

    return run, script


GOOD_ANSWERS = ["Ada", "Admin", "HQ 1", "+381601234567", "Boss@Example.com"]


def test_create_admin_creates_lowercase_email_admin_and_refuses_a_second(create_admin_script):
    run, script = create_admin_script
    run(GOOD_ANSWERS, ["AdminPassword123", "AdminPassword123"])

    from app.models.entities import Role, User

    with script.SessionLocal() as db:
        admin = db.query(User).one()
        assert (admin.email, admin.role) == ("boss@example.com", Role.ADMIN)

    with pytest.raises(SystemExit, match="already exists"):
        run(GOOD_ANSWERS, ["AdminPassword123", "AdminPassword123"])


@pytest.mark.parametrize(
    ("passwords", "message"),
    [
        (["AdminPassword123", "different-one-123"], "not the same"),
        (["short", "short"], "at least 10"),
        (["p" * 73, "p" * 73], "72 bytes"),
    ],
)
def test_create_admin_rejects_bad_passwords(create_admin_script, passwords, message):
    run, _ = create_admin_script
    with pytest.raises(SystemExit, match=message):
        run(GOOD_ANSWERS, passwords)


def test_create_admin_rejects_invalid_email(create_admin_script):
    run, _ = create_admin_script
    answers = [*GOOD_ANSWERS[:4], "not-an-email"]
    with pytest.raises(SystemExit, match="Invalid e-mail"):
        run(answers, ["AdminPassword123", "AdminPassword123"])
