from collections.abc import Generator
from datetime import timedelta

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    require_agent,
    require_customer,
    require_manager,
    require_staff,
)
from app.core.config import get_settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.main import app
from app.models.enums import UserRole
from app.models.user import User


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


def _create_user_with_role(
    db_session: Session,
    *,
    email: str,
    password: str = "StrongPass1",
    role: UserRole = UserRole.CUSTOMER,
    is_active: bool = True,
) -> User:
    user = User(
        email=email.strip().lower(),
        full_name=f"{role.value.title()} User",
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


# --- Password hashing tests ---


def test_argon2id_password_hashing_and_verification() -> None:
    hashed = hash_password("SecurePass99")

    assert hashed != "SecurePass99"
    assert hashed.startswith("$argon2id$")
    assert verify_password("SecurePass99", hashed) is True
    assert verify_password("WrongPass99", hashed) is False
    assert verify_password("SecurePass99", "not-a-valid-hash") is False


# --- Registration tests ---


def test_register_success_hashes_password_and_hides_hash(
    client: TestClient,
    db_session: Session,
) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "  Alice@Example.com ",
            "full_name": "  Alice Support  ",
            "password": "Password123",
        },
    )

    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "alice@example.com"
    assert data["full_name"] == "Alice Support"
    assert data["role"] == "customer"
    assert data["is_active"] is True
    assert data["team_id"] is None
    assert "password" not in data
    assert "password_hash" not in data

    user = db_session.execute(
        select(User).where(User.email == "alice@example.com")
    ).scalar_one()
    assert user.password_hash != "Password123"
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password("Password123", user.password_hash) is True


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    payload = {
        "email": "dup@example.com",
        "full_name": "Dup User",
        "password": "Password123",
    }
    first = client.post("/api/v1/auth/register", json=payload)
    second = client.post(
        "/api/v1/auth/register",
        json={**payload, "email": "DUP@example.com"},
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "CONFLICT"
    assert second.json()["error"]["message"] == "An account with this email already exists."


@pytest.mark.parametrize(
    "bad_email",
    ["not-an-email", "missing@domain", "@example.com", ""],
)
def test_register_invalid_email_returns_422(
    client: TestClient,
    bad_email: str,
) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": bad_email,
            "full_name": "Valid Name",
            "password": "Password123",
        },
    )
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "weak_password",
    ["short1", "onlyletters", "1234567890", "       "],
)
def test_register_weak_password_returns_422(
    client: TestClient,
    weak_password: str,
) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "weak@example.com",
            "full_name": "Weak Pass User",
            "password": weak_password,
        },
    )
    assert resp.status_code == 422


def test_register_rejects_role_escalation_attempt(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "hacker@example.com",
            "full_name": "Sneaky User",
            "password": "Password123",
            "role": "manager",
        },
    )
    assert resp.status_code == 422


# --- Login tests ---


def test_login_success_returns_bearer_jwt(
    client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user_with_role(db_session, email="login@example.com")

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "LOGIN@example.com", "password": "StrongPass1"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str) and len(body["access_token"]) > 20

    token_data = decode_access_token(body["access_token"])
    assert token_data.user_id == user.id
    assert token_data.role == UserRole.CUSTOMER


def test_login_wrong_password_and_nonexistent_user_return_generic_401(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user_with_role(db_session, email="real@example.com")

    wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "real@example.com", "password": "WrongPassword1"},
    )
    missing_user = client.post(
        "/api/v1/auth/login",
        json={"email": "ghost@example.com", "password": "WrongPassword1"},
    )

    assert wrong_pw.status_code == 401
    assert missing_user.status_code == 401
    assert wrong_pw.json()["error"]["code"] == "UNAUTHORIZED"
    assert wrong_pw.json()["error"]["message"] == "Invalid email or password."
    assert missing_user.json()["error"]["code"] == "UNAUTHORIZED"
    assert missing_user.json()["error"]["message"] == "Invalid email or password."


def test_login_inactive_user_returns_401(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user_with_role(
        db_session,
        email="inactive@example.com",
        is_active=False,
    )

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@example.com", "password": "StrongPass1"},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"
    assert resp.json()["error"]["message"] == "Invalid email or password."


# --- JWT validation tests ---


def test_jwt_valid_expired_invalid_signature_and_malformed() -> None:
    settings = get_settings()

    valid = create_access_token(user_id=42, role=UserRole.AGENT)
    decoded = decode_access_token(valid)
    assert decoded.user_id == 42
    assert decoded.role == UserRole.AGENT

    expired = create_access_token(
        user_id=42,
        role=UserRole.AGENT,
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(expired)

    wrong_sig = jwt.encode(
        {
            "sub": "42",
            "role": "agent",
            "type": "access",
            "iat": 1700000000,
            "exp": 9999999999,
        },
        "completely-different-secret-key-for-testing",
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_sig)

    with pytest.raises(TokenValidationError):
        decode_access_token("not.a.valid.jwt")

    wrong_type = jwt.encode(
        {
            "sub": "42",
            "role": "agent",
            "type": "refresh",
            "iat": 1700000000,
            "exp": 9999999999,
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_type)


# --- GET /me tests ---


def test_get_me_authenticated_returns_safe_profile(
    client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user_with_role(
        db_session,
        email="me@example.com",
        role=UserRole.AGENT,
    )
    token = create_access_token(user_id=user.id, role=user.role)

    resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == user.id
    assert body["email"] == "me@example.com"
    assert body["role"] == "agent"
    assert "password_hash" not in body


def test_get_me_missing_invalid_expired_token_return_401(
    client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user_with_role(db_session, email="token401@example.com")
    expired = create_access_token(
        user_id=user.id,
        role=user.role,
        expires_delta=timedelta(seconds=-5),
    )

    missing = client.get("/api/v1/auth/me")
    malformed = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer garbage.token.here"},
    )
    expired_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired}"},
    )
    wrong_scheme = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Basic {expired}"},
    )

    for resp in (missing, malformed, expired_resp, wrong_scheme):
        assert resp.status_code == 401
        assert resp.headers.get("www-authenticate") == "Bearer"


# --- Role-based authorization tests (isolated test-only FastAPI app) ---


@pytest.fixture
def rbac_client(db_session: Session) -> Generator[TestClient, None, None]:
    test_app = FastAPI()

    @test_app.get("/customer")
    def customer_route(user: User = Depends(require_customer)) -> dict[str, str]:
        return {"role": user.role.value}

    @test_app.get("/agent")
    def agent_route(user: User = Depends(require_agent)) -> dict[str, str]:
        return {"role": user.role.value}

    @test_app.get("/manager")
    def manager_route(user: User = Depends(require_manager)) -> dict[str, str]:
        return {"role": user.role.value}

    @test_app.get("/staff")
    def staff_route(user: User = Depends(require_staff)) -> dict[str, str]:
        return {"role": user.role.value}

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    test_app.dependency_overrides[get_db] = _override_get_db
    with TestClient(test_app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("role", "expected_statuses"),
    [
        (
            UserRole.CUSTOMER,
            {"/customer": 200, "/agent": 403, "/manager": 403, "/staff": 403},
        ),
        (
            UserRole.AGENT,
            {"/customer": 403, "/agent": 200, "/manager": 403, "/staff": 200},
        ),
        (
            UserRole.MANAGER,
            {"/customer": 403, "/agent": 403, "/manager": 200, "/staff": 200},
        ),
    ],
)
def test_rbac_dependencies_enforce_roles(
    rbac_client: TestClient,
    db_session: Session,
    role: UserRole,
    expected_statuses: dict[str, int],
) -> None:
    user = _create_user_with_role(
        db_session,
        email=f"{role.value}@example.com",
        role=role,
    )
    token = create_access_token(user_id=user.id, role=user.role)
    headers = {"Authorization": f"Bearer {token}"}

    for path, expected_status in expected_statuses.items():
        resp = rbac_client.get(path, headers=headers)
        assert resp.status_code == expected_status, (
            f"role={role.value} path={path}: expected {expected_status}, got {resp.status_code}"
        )
