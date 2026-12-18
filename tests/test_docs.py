"""Документация API полная и совпадает с реальными ответами."""

import pytest
from fastapi.testclient import TestClient

from recommendations_service import create_app
from service.http.schemas import ErrorResponse

ERROR_REF = "#/components/schemas/ErrorResponse"


@pytest.fixture
def spec(client) -> dict:
    return client.get("/openapi.json").json()


def operations(spec):
    for path, methods in spec["paths"].items():
        for method, op in methods.items():
            yield f"{method.upper()} {path}", op


def error_ref(op, code: str) -> str | None:
    response = op["responses"].get(code, {})
    return response.get("content", {}).get("application/json", {}).get(
        "schema", {}
    ).get("$ref")


def test_every_tag_is_described(spec):
    described = {t["name"] for t in spec["tags"] if t.get("description")}
    used = {tag for _, op in operations(spec) for tag in op["tags"]}
    assert used <= described


def test_every_operation_is_documented(spec):
    for name, op in operations(spec):
        assert op.get("summary"), f"{name}: нет summary"
        assert op.get("description"), f"{name}: нет описания"
        assert op.get("tags"), f"{name}: нет тега"
        assert op["operationId"].isidentifier(), f"{name}: operationId"
        success = [c for c in op["responses"] if c.startswith("2")]
        assert success, f"{name}: нет успешного ответа"
        for code in success:
            assert op["responses"][code]["description"] != (
                "Successful Response"
            ), f"{name}: ответ {code} без своего описания"


def test_every_parameter_is_described(spec):
    for name, op in operations(spec):
        for param in op.get("parameters", []):
            assert param.get("description"), f"{name}: {param['name']}"


def test_errors_are_documented_with_common_schema(spec):
    for name, op in operations(spec):
        assert error_ref(op, "500") == ERROR_REF, f"{name}: 500"
        if op.get("parameters") or op.get("requestBody"):
            assert error_ref(op, "422") == ERROR_REF, f"{name}: 422"
    add_event = spec["paths"]["/events"]["post"]
    assert error_ref(add_event, "404") == ERROR_REF
    assert "HTTPValidationError" not in spec["components"]["schemas"]


def test_every_schema_and_field_is_described(spec):
    for name, schema in spec["components"]["schemas"].items():
        assert schema.get("description"), f"{name}: нет описания"
        for field, prop in schema.get("properties", {}).items():
            assert prop.get("description"), f"{name}.{field}: нет описания"


def test_response_models_have_examples(spec):
    for name, schema in spec["components"]["schemas"].items():
        if name in {"Source", "ErrorDetail"}:
            continue  # перечисление и вложенная часть ErrorResponse
        assert schema.get("examples"), f"{name}: нет примера"


def test_scalar_docs_page(client):
    page = client.get("/docs")
    assert page.status_code == 200
    assert "@scalar/api-reference" in page.text
    assert "swagger-ui" not in page.text.lower()
    assert '"telemetry": false' in page.text


# ------------------------------------------- реальные ошибки = документация


def assert_error(response, status_code: int, code: str) -> dict:
    assert response.status_code == status_code
    body = ErrorResponse.model_validate(response.json())
    assert body.error.code == code
    return response.json()


def test_unknown_track_error(client):
    assert_error(
        client.post("/events", json={"user_id": 1, "track_id": 999}),
        404, "unknown_track",
    )


def test_validation_error_lists_fields(client):
    body = assert_error(
        client.get("/recommendations/1", params={"k": 0}),
        422, "validation_error",
    )
    assert body["error"]["details"][0]["loc"] == ["query", "k"]
    assert_error(client.post("/events", json={"user_id": 1}),
                 422, "validation_error")
    assert_error(client.get("/recommendations/-1"), 422, "validation_error")


def test_unknown_path_and_method(client):
    assert_error(client.get("/nope"), 404, "not_found")
    assert_error(client.get("/redoc"), 404, "not_found")
    assert_error(client.put("/events"), 405, "method_not_allowed")


def test_internal_error_is_hidden_and_formatted(client):
    container = client.app.state.container

    class Broken:
        def execute(self, user_id: int, k: int):
            raise RuntimeError("secret internal detail")

    broken = type(container)(**{
        **container.__dict__, "get_recommendations": Broken(),
    })
    app = create_app(lambda: broken)
    with TestClient(app, raise_server_exceptions=False) as raw:
        body = assert_error(
            raw.get("/recommendations/1"), 500, "internal_error",
        )
    assert "secret" not in body["error"]["message"]
