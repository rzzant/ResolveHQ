from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import app

client = TestClient(app)


class _FailingSession:
    def execute(self, *args, **kwargs):
        raise OperationalError(
            "SELECT 1",
            {},
            Exception("internal password or host leak"),
        )


def _override_get_db_failing() -> Generator[_FailingSession, None, None]:
    yield _FailingSession()


def test_health_check_returns_ok_with_database_connected() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_health_check_returns_503_when_database_unavailable() -> None:
    app.dependency_overrides[get_db] = _override_get_db_failing
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert body["error"]["message"] == "Database unavailable"
    assert body["error"]["request_id"]
    assert "internal password or host leak" not in response.text
