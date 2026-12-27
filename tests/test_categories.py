from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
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


def _hdr(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id=user.id, role=user.role)}"}


def test_category_crud_deactivation_and_historical_ticket_preservation(
    client: TestClient,
    db_session: Session,
) -> None:
    pw = hash_password("Password123")
    mgr = User(email="catmgr@example.com", full_name="Cat Mgr", password_hash=pw, role=UserRole.MANAGER)
    cust = User(email="catcust@example.com", full_name="Cat Cust", password_hash=pw, role=UserRole.CUSTOMER)
    agent = User(email="catagt@example.com", full_name="Cat Agent", password_hash=pw, role=UserRole.AGENT)
    db_session.add_all([mgr, cust, agent])
    db_session.commit()

    # Non-managers cannot create
    assert client.post("/api/v1/categories", json={"name": "Access"}, headers=_hdr(cust)).status_code == 403
    assert client.post("/api/v1/categories", json={"name": "Access"}, headers=_hdr(agent)).status_code == 403

    # Manager creates category; duplicate -> 409
    c = client.post(
        "/api/v1/categories",
        json={"name": "Account Access", "description": "Login and MFA"},
        headers=_hdr(mgr),
    )
    assert c.status_code == 201
    cid = c.json()["id"]
    assert c.json()["is_active"] is True

    assert (
        client.post(
            "/api/v1/categories",
            json={"name": "Account Access"},
            headers=_hdr(mgr),
        ).status_code
        == 409
    )

    # Customer creates a ticket referencing this active category
    ticket = client.post(
        "/api/v1/tickets",
        json={
            "title": "Locked out",
            "description": "MFA token stopped working",
            "category_id": cid,
        },
        headers=_hdr(cust),
    )
    assert ticket.status_code == 201
    tid = ticket.json()["id"]

    # Update category name
    upd = client.patch(
        f"/api/v1/categories/{cid}",
        json={"name": "Access & MFA"},
        headers=_hdr(mgr),
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Access & MFA"

    # Customer/agent can list active categories
    assert cid in [x["id"] for x in client.get("/api/v1/categories", headers=_hdr(cust)).json()]
    assert cid in [x["id"] for x in client.get("/api/v1/categories", headers=_hdr(agent)).json()]

    # Deactivate category (204)
    assert client.delete(f"/api/v1/categories/{cid}", headers=_hdr(cust)).status_code == 403
    assert client.delete(f"/api/v1/categories/{cid}", headers=_hdr(mgr)).status_code == 204

    # Hidden from active list, still retrievable by ID with is_active=False
    assert cid not in [x["id"] for x in client.get("/api/v1/categories", headers=_hdr(cust)).json()]
    fetched_cat = client.get(f"/api/v1/categories/{cid}", headers=_hdr(mgr))
    assert fetched_cat.status_code == 200
    assert fetched_cat.json()["is_active"] is False

    # Inactive category rejected on NEW ticket creation (409)
    rejected = client.post(
        "/api/v1/tickets",
        json={
            "title": "New ticket bad cat",
            "description": "Should fail because category is inactive",
            "category_id": cid,
        },
        headers=_hdr(cust),
    )
    assert rejected.status_code == 409

    # Historical ticket remains readable and retains category reference!
    historical = client.get(f"/api/v1/tickets/{tid}", headers=_hdr(cust))
    assert historical.status_code == 200
    assert historical.json()["category"]["id"] == cid
    assert historical.json()["category"]["name"] == "Access & MFA"
