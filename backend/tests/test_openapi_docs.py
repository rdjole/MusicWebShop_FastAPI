"""The API documentation (Swagger) must be grouped per resource and describe every endpoint."""

import pytest

from app.main import OPENAPI_TAGS, app

EXPECTED_SECTION_OF_PREFIX = {
    "/api/auth": "Authentication",
    "/api/items": "Items",
    "/api/users": "Users",
    "/api/carts/cartItems": "Cart items",
    "/api/carts": "Carts",
    "/api/payments": "Payments",
}
HTTP_METHODS = {"get", "post", "put", "delete", "patch"}


@pytest.fixture(scope="module")
def schema():
    return app.openapi()


def _operations(schema):
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if method in HTTP_METHODS:
                yield path, method, operation


def test_sections_are_declared_in_a_fixed_order(schema):
    names = [tag["name"] for tag in schema["tags"]]
    assert names == [
        "System",
        "Authentication",
        "Items",
        "Users",
        "Carts",
        "Cart items",
        "Payments",
    ]
    assert all(tag["description"] for tag in OPENAPI_TAGS)


def test_every_endpoint_has_exactly_one_section_and_a_summary(schema):
    for path, method, operation in _operations(schema):
        assert len(operation["tags"]) == 1, f"{method.upper()} {path}"
        assert operation.get("summary"), f"{method.upper()} {path} has no summary"
        assert operation.get("description"), f"{method.upper()} {path} has no description"


def test_each_endpoint_is_listed_in_the_section_of_its_resource(schema):
    for path, method, operation in _operations(schema):
        if not path.startswith("/api"):
            assert operation["tags"] == ["System"]
            continue
        # the longest matching prefix wins, so /api/carts/cartItems is not filed under Carts
        prefix = max((p for p in EXPECTED_SECTION_OF_PREFIX if path.startswith(p)), key=len)
        assert operation["tags"] == [EXPECTED_SECTION_OF_PREFIX[prefix]], f"{method.upper()} {path}"


def test_protected_endpoints_document_401_and_403(schema):
    operation = schema["paths"]["/api/users"]["get"]
    assert {"401", "403"} <= set(operation["responses"])
    assert schema["components"]["securitySchemes"]


def test_list_and_detail_responses_have_models(schema):
    items_ok = schema["paths"]["/api/items"]["get"]["responses"]["200"]
    assert items_ok["content"]["application/json"]["schema"]["$ref"].endswith("/ItemPage")

    cart_ok = schema["paths"]["/api/carts/{cart_id}"]["get"]["responses"]["200"]
    assert cart_ok["content"]["application/json"]["schema"]["$ref"].endswith("/CartOut")


def test_query_parameters_use_the_names_the_angular_client_sends(schema):
    parameters = {p["name"] for p in schema["paths"]["/api/items"]["get"]["parameters"]}
    assert {"pageNumber", "pageSize", "sortBy", "type", "format", "name", "author"} <= parameters


def test_swagger_ui_and_openapi_are_served(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200
