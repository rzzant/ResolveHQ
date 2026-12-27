from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import get_db
from app.main import app
from app.models.enums import UserRole
from app.models.team import Team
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


def test_team_lifecycle_membership_and_authorization(
    client: TestClient,
    db_session: Session,
) -> None:
    pw = hash_password("Password123")
    existing_team = Team(name="Existing Ops")
    db_session.add(existing_team)
    db_session.flush()

    mgr_new = User(email="mgrnew@example.com", full_name="New Mgr", password_hash=pw, role=UserRole.MANAGER, team_id=None)
    mgr_other = User(email="mgroth@example.com", full_name="Other Mgr", password_hash=pw, role=UserRole.MANAGER, team_id=existing_team.id)
    agent = User(email="tmagent@example.com", full_name="Free Agent", password_hash=pw, role=UserRole.AGENT, team_id=None)
    cust = User(email="tmcust@example.com", full_name="Customer", password_hash=pw, role=UserRole.CUSTOMER, team_id=None)
    db_session.add_all([mgr_new, mgr_other, agent, cust])
    db_session.commit()

    # Customer & agent cannot create team (403); manager already in a team cannot create another (403)
    assert client.post("/api/v1/teams", json={"name": "Hack"}, headers=_hdr(cust)).status_code == 403
    assert client.post("/api/v1/teams", json={"name": "Hack"}, headers=_hdr(agent)).status_code == 403
    assert client.post("/api/v1/teams", json={"name": "Second"}, headers=_hdr(mgr_other)).status_code == 403

    # Duplicate team name -> 409
    assert client.post("/api/v1/teams", json={"name": "Existing Ops"}, headers=_hdr(mgr_new)).status_code == 409

    # New manager creates team and is attached automatically
    created = client.post(
        "/api/v1/teams",
        json={"name": "Billing Team", "description": "Billing issues"},
        headers=_hdr(mgr_new),
    )
    assert created.status_code == 201
    tid = created.json()["id"]

    # List teams returns only own team
    assert [t["id"] for t in client.get("/api/v1/teams", headers=_hdr(mgr_new)).json()] == [tid]
    assert client.get(f"/api/v1/teams/{tid}", headers=_hdr(mgr_other)).status_code == 404

    # Cross-team update denied (403)
    assert (
        client.patch(
            f"/api/v1/teams/{tid}",
            json={"name": "Stolen"},
            headers=_hdr(mgr_other),
        ).status_code
        == 403
    )

    # Authorized manager updates team
    upd = client.patch(
        f"/api/v1/teams/{tid}",
        json={"name": "Billing & Refunds"},
        headers=_hdr(mgr_new),
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Billing & Refunds"

    # Add member -> 201; duplicate add -> 409; invalid user -> 404; other manager -> 403
    assert (
        client.post(
            f"/api/v1/teams/{tid}/members",
            json={"user_id": agent.id},
            headers=_hdr(mgr_other),
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/teams/{tid}/members",
            json={"user_id": agent.id},
            headers=_hdr(agent),
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/teams/{tid}/members",
            json={"user_id": 999999},
            headers=_hdr(mgr_new),
        ).status_code
        == 404
    )
    added = client.post(
        f"/api/v1/teams/{tid}/members",
        json={"user_id": agent.id},
        headers=_hdr(mgr_new),
    )
    assert added.status_code == 201
    assert added.json()["team_id"] == tid

    assert (
        client.post(
            f"/api/v1/teams/{tid}/members",
            json={"user_id": agent.id},
            headers=_hdr(mgr_new),
        ).status_code
        == 409
    )

    # Cross-team member move rejected (409)
    assert (
        client.post(
            f"/api/v1/teams/{existing_team.id}/members",
            json={"user_id": agent.id},
            headers=_hdr(mgr_other),
        ).status_code
        == 409
    )

    # Detail shows both manager and agent
    detail = client.get(f"/api/v1/teams/{tid}", headers=_hdr(agent))
    assert detail.status_code == 200
    assert {m["id"] for m in detail.json()["members"]} == {mgr_new.id, agent.id}

    # Manager cannot remove themselves (400)
    assert (
        client.delete(
            f"/api/v1/teams/{tid}/members/{mgr_new.id}",
            headers=_hdr(mgr_new),
        ).status_code
        == 400
    )

    # Remove agent -> 204 and user preserved
    assert (
        client.delete(
            f"/api/v1/teams/{tid}/members/{agent.id}",
            headers=_hdr(mgr_new),
        ).status_code
        == 204
    )
    db_session.refresh(agent)
    assert agent.team_id is None
    assert agent.is_active is True
