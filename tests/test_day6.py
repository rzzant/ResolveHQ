from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.orm import Session

from app.core import cache as cache_mod
from app.core.config import Settings
from app.core.exceptions import register_exception_handlers
from app.core.middleware import RequestLoggingMiddleware, resolve_request_id
from app.core.rate_limit import check_rate_limit, get_client_ip
from app.core.security import create_access_token, hash_password
from app.db.session import get_db
from app.main import app
from app.models.enums import TicketStatus, UserRole
from app.models.team import Team
from app.models.ticket import Ticket
from app.models.user import User


class _FakeRedis:
    """In-memory Redis stub for deterministic cache and rate-limit tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def setex(self, key: str, ttl: int, value: str) -> bool:
        self.store[key] = value
        self.ttls[key] = ttl
        return True

    def incr(self, key: str) -> int:
        val = int(self.store.get(key, "0")) + 1
        self.store[key] = str(val)
        return val

    def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    def ttl(self, key: str) -> int:
        return self.ttls.get(key, 60)


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _hdr(user: User, extra: dict[str, str] | None = None) -> dict[str, str]:
    hdrs = {"Authorization": f"Bearer {create_access_token(user_id=user.id, role=user.role)}"}
    if extra:
        hdrs.update(extra)
    return hdrs


# --- Request ID & structured logging ---


def test_request_id_propagation_and_sanitization(client: TestClient) -> None:
    valid_id = "trace-abc_123.ok"
    r1 = client.get("/health", headers={"X-Request-ID": valid_id})
    assert r1.status_code == 200
    assert r1.headers["X-Request-ID"] == valid_id

    # Invalid / log-injection request IDs must be replaced with safe generated hex IDs
    bad_id = "bad\nid;drop table users;"
    r2 = client.get("/health", headers={"X-Request-ID": bad_id})
    assert r2.status_code == 200
    assert r2.headers["X-Request-ID"] != bad_id
    assert len(r2.headers["X-Request-ID"]) == 32
    assert resolve_request_id(None) != bad_id


def test_request_logging_emits_metadata_without_secrets(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("INFO", logger="resolvehq.http"):
        resp = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer super-secret-jwt-token"},
        )
    assert resp.status_code == 401
    log_text = caplog.text
    assert "request_completed" in log_text
    assert "super-secret-jwt-token" not in log_text
    assert "Authorization" not in log_text


# --- Centralized error handling ---


def test_standardized_error_envelope_across_status_codes(client: TestClient) -> None:
    # 401
    r401 = client.get("/api/v1/auth/me", headers={"X-Request-ID": "err-401"})
    assert r401.status_code == 401
    assert r401.json()["error"]["code"] == "UNAUTHORIZED"
    assert r401.json()["error"]["request_id"] == "err-401"

    # 404
    r404 = client.get("/api/v1/nonexistent-route", headers={"X-Request-ID": "err-404"})
    assert r404.status_code == 404
    assert r404.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    assert r404.json()["error"]["request_id"] == "err-404"

    # 422 (must NOT echo raw invalid password input)
    r422 = client.post(
        "/api/v1/auth/register",
        json={"email": "bad", "full_name": "X", "password": "weak"},
        headers={"X-Request-ID": "err-422"},
    )
    assert r422.status_code == 422
    assert r422.json()["error"]["code"] == "VALIDATION_ERROR"
    assert r422.json()["error"]["request_id"] == "err-422"
    assert "weak" not in r422.text


def test_unhandled_exception_returns_generic_500_without_traceback() -> None:
    boom_app = FastAPI()
    boom_app.add_middleware(RequestLoggingMiddleware)
    register_exception_handlers(boom_app)

    @boom_app.get("/boom")
    def boom() -> None:
        raise RuntimeError("SELECT * FROM users WHERE secret_key='leak'")

    with TestClient(boom_app, raise_server_exceptions=False) as tc:
        resp = tc.get("/boom", headers={"X-Request-ID": "boom-1"})

    assert resp.status_code == 500
    assert resp.json() == {
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected error occurred.",
            "request_id": "boom-1",
        }
    }
    assert "secret_key" not in resp.text
    assert "Traceback" not in resp.text


# --- Redis workload caching & invalidation ---


def test_workload_cache_miss_hit_ttl_invalidation_and_isolation(
    client: TestClient,
    db_session: Session,
) -> None:
    fake_redis = _FakeRedis()
    ta = Team(name="Cache Team A")
    tb = Team(name="Cache Team B")
    db_session.add_all([ta, tb])
    db_session.flush()

    pw = hash_password("Password123")
    cust = User(email="cachec@example.com", full_name="C", password_hash=pw, role=UserRole.CUSTOMER, team_id=ta.id)
    agent = User(email="cachea@example.com", full_name="A", password_hash=pw, role=UserRole.AGENT, team_id=ta.id)
    ma = User(email="cachema@example.com", full_name="MA", password_hash=pw, role=UserRole.MANAGER, team_id=ta.id)
    mb = User(email="cachemb@example.com", full_name="MB", password_hash=pw, role=UserRole.MANAGER, team_id=tb.id)
    db_session.add_all([cust, agent, ma, mb])
    db_session.flush()

    ticket = Ticket(
        title="Cache invalidation ticket",
        description="Unassigned initially",
        created_by_id=cust.id,
        team_id=ta.id,
        status=TicketStatus.OPEN,
        version=1,
    )
    db_session.add(ticket)
    db_session.commit()

    with patch.object(cache_mod, "get_redis_client", return_value=fake_redis):
        # First call: cache miss -> populates Redis with TTL
        r1 = client.get("/api/v1/reports/workload", headers=_hdr(ma))
        assert r1.status_code == 200
        assert r1.json()["items"][0]["total_active_count"] == 0
        summary_key = f"workload:team:{ta.id}:v0:summary"
        assert summary_key in fake_redis.store
        assert fake_redis.ttls[summary_key] == 60

        # Second call: served from cache
        with patch("app.services.report_service.cache_get_json", wraps=cache_mod.cache_get_json) as spy:
            r2 = client.get("/api/v1/reports/workload", headers=_hdr(ma))
            assert r2.status_code == 200
            spy.assert_called_once_with(summary_key)

        # Cross-team isolation: manager B gets 403 BEFORE cache read
        with patch("app.services.report_service.cache_get_json") as spy_b:
            r_cross = client.get(f"/api/v1/reports/workload/{agent.id}", headers=_hdr(mb))
            assert r_cross.status_code == 403
            spy_b.assert_not_called()

        # Assign ticket -> bumps team namespace version so fresh DB count is returned
        assigned = client.patch(
            f"/api/v1/tickets/{ticket.id}/assign",
            json={"agent_id": agent.id},
            headers=_hdr(ma),
        )
        assert assigned.status_code == 200

        r3 = client.get("/api/v1/reports/workload", headers=_hdr(ma))
        assert r3.status_code == 200
        assert r3.json()["items"][0]["assigned_count"] == 1
        assert f"workload:team:{ta.id}:v1:summary" in fake_redis.store


def test_workload_falls_back_to_postgres_when_redis_down(
    client: TestClient,
    db_session: Session,
) -> None:
    team = Team(name="Fallback Team")
    db_session.add(team)
    db_session.flush()
    pw = hash_password("Password123")
    ma = User(email="fbm@example.com", full_name="FBM", password_hash=pw, role=UserRole.MANAGER, team_id=team.id)
    agent = User(email="fba@example.com", full_name="FBA", password_hash=pw, role=UserRole.AGENT, team_id=team.id)
    db_session.add_all([ma, agent])
    db_session.commit()

    broken = MagicMock()
    broken.get.side_effect = RedisConnectionError("redis down")
    broken.setex.side_effect = RedisConnectionError("redis down")

    with patch.object(cache_mod, "get_redis_client", return_value=broken):
        resp = client.get("/api/v1/reports/workload", headers=_hdr(ma))
    assert resp.status_code == 200
    assert resp.json()["items"][0]["agent_id"] == agent.id


# --- Rate limiting ---


def test_rate_limit_enforces_429_retry_after_and_client_isolation() -> None:
    fake_redis = _FakeRedis()
    with patch("app.core.rate_limit.get_redis_client", return_value=fake_redis):
        check_rate_limit("login", "10.0.0.1", limit=2, window_seconds=60)
        check_rate_limit("login", "10.0.0.1", limit=2, window_seconds=60)
        with pytest.raises(Exception) as exc_info:
            check_rate_limit("login", "10.0.0.1", limit=2, window_seconds=60)
        assert exc_info.value.status_code == 429
        assert int(exc_info.value.headers["Retry-After"]) >= 1

        # Separate client IP is unaffected
        check_rate_limit("login", "10.0.0.2", limit=2, window_seconds=60)


def test_rate_limit_fails_open_when_redis_unavailable() -> None:
    broken = MagicMock()
    broken.incr.side_effect = RedisConnectionError("redis down")
    with patch("app.core.rate_limit.get_redis_client", return_value=broken):
        check_rate_limit("login", "10.0.0.9", limit=1, window_seconds=60)


def test_client_ip_ignores_spoofed_forwarded_for_by_default() -> None:
    req = MagicMock()
    req.headers = {"x-forwarded-for": "1.2.3.4"}
    req.client = MagicMock(host="127.0.0.1")
    assert get_client_ip(req) == "127.0.0.1"

    req.headers = {"x-forwarded-for": "not-an-ip"}
    with patch("app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.trust_proxy_headers = True
        assert get_client_ip(req) == "127.0.0.1"

        req.headers = {"x-forwarded-for": "203.0.113.10, 10.0.0.1"}
        assert get_client_ip(req) == "203.0.113.10"


# --- Config & secret validation ---


def test_production_rejects_weak_or_placeholder_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            debug=False,
            database_url="postgresql+psycopg://u:p@db:5432/app",
            jwt_secret_key="replace_with_a_32_byte_random_secret",
        )

    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            debug=False,
            database_url="postgresql+psycopg://u:p@db:5432/app",
            jwt_secret_key="short-secret",
        )

    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            debug=True,
            database_url="postgresql+psycopg://u:p@db:5432/app",
            jwt_secret_key="a" * 40,
        )

    ok = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql+psycopg://u:p@db:5432/app",
        jwt_secret_key="x" * 48,
    )
    assert ok.app_env == "production"

    # Cloud postgres:// and postgresql:// URLs normalize to psycopg v3 dialect
    normalized_1 = Settings(
        app_env="production",
        debug=False,
        database_url="postgres://u:p@host:5432/app",
        jwt_secret_key="x" * 48,
    )
    assert normalized_1.database_url.startswith("postgresql+psycopg://")

    normalized_2 = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql://u:p@host:5432/app",
        jwt_secret_key="x" * 48,
    )
    assert normalized_2.database_url.startswith("postgresql+psycopg://")

    # Wildcard CORS rejected in production
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            debug=False,
            cors_origins="*",
            database_url="postgresql+psycopg://u:p@host:5432/app",
            jwt_secret_key="x" * 48,
        )


# --- Readiness endpoint ---


def test_readiness_endpoint_optional_vs_required_redis(client: TestClient) -> None:
    with patch("app.main.ping_redis", return_value=True):
        ok = client.get("/ready")
    assert ok.status_code == 200
    assert ok.json() == {
        "status": "ready",
        "checks": {"database": "ok", "redis": "ok"},
    }

    with patch("app.main.ping_redis", return_value=False):
        degraded = client.get("/ready")
    assert degraded.status_code == 200
    assert degraded.json()["checks"]["redis"] == "unavailable"

    with (
        patch("app.main.ping_redis", return_value=False),
        patch("app.main.settings.redis_required", True),
    ):
        not_ready = client.get("/ready")
    assert not_ready.status_code == 503
    assert not_ready.json()["status"] == "not_ready"
