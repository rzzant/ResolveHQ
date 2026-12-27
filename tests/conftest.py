from collections.abc import Generator

import pytest
from sqlalchemy.orm import Session

from app.db.session import engine


@pytest.fixture(autouse=True)
def _isolate_rate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disable shared Redis rate-limit counters during general API tests.

    Dedicated rate-limit tests in tests/test_day6.py call check_rate_limit()
    directly against an in-memory Redis stub.
    """
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Yield a SQLAlchemy session wrapped in an outer rolled-back transaction.

    Using join_transaction_mode="create_savepoint" allows tests to call
    session.commit() and test real PostgreSQL constraints (UNIQUE, FK, CHECK,
    NOT NULL) without ever persisting rows to the development database.
    """
    connection = engine.connect()
    outer_tx = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        if outer_tx.is_active:
            outer_tx.rollback()
        connection.close()
