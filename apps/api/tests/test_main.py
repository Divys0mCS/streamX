import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import Settings, create_app


def test_lifecycle_and_health() -> None:
    app = create_app(Settings(environment="test"))
    with TestClient(app) as client:
        assert app.state.ready
        for path in ("/health", "/api/v1/health"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.json() == {"status": "ok", "service": "streamx-api"}
        assert client.get("/api/v1/metadata").json()["milestone"] == "P1.1"
        assert "/api/v1/health" in client.get("/openapi.json").json()["paths"]
    assert not app.state.ready


@pytest.mark.parametrize(
    "origin", ["*", "https://example.com", "http://localhost/path"]
)
def test_bad_origins(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings(origins=[origin])


def test_bad_port() -> None:
    with pytest.raises(ValidationError):
        Settings(port=80)


def test_error_and_cors() -> None:
    with TestClient(create_app()) as client:
        result = client.get("/absent", headers={"Origin": "http://localhost:3000"})
        assert result.status_code == 404
        assert result.json()["error"]["request_id"] == result.headers["X-Request-ID"]
        assert result.headers["access-control-allow-origin"] == "http://localhost:3000"
        denied = client.get("/health", headers={"Origin": "http://example.test"})
        assert "access-control-allow-origin" not in denied.headers
        assert denied.headers["X-Request-ID"] != result.headers["X-Request-ID"]
