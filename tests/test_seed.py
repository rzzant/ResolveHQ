from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ticket import Ticket
from app.models.user import User
from scripts.seed import seed_database


def test_seed_script_is_idempotent(db_session: Session) -> None:
    seed_database(db_session, "DemoPass123")
    first_users = db_session.execute(select(func.count(User.id))).scalar_one()
    first_tickets = db_session.execute(select(func.count(Ticket.id))).scalar_one()

    # Running a second time must not duplicate records
    seed_database(db_session, "DemoPass123")
    second_users = db_session.execute(select(func.count(User.id))).scalar_one()
    second_tickets = db_session.execute(select(func.count(Ticket.id))).scalar_one()

    assert first_users == second_users
    assert first_tickets == second_tickets
    assert second_users >= 5
    assert second_tickets >= 6
