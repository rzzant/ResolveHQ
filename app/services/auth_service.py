from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token,
    hash_password,
    verify_dummy_password,
    verify_password,
)
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import Token, UserRegister


class EmailAlreadyExistsError(Exception):
    """Raised when registering with an email that is already in use."""


class InvalidCredentialsError(Exception):
    """Raised when login credentials are invalid or the account is inactive."""


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_user_by_email(db: Session, email: str) -> User | None:
    normalized = normalize_email(email)
    stmt = select(User).where(User.email == normalized)
    return db.execute(stmt).scalar_one_or_none()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


def register_user(db: Session, payload: UserRegister) -> User:
    normalized_email = normalize_email(payload.email)
    if get_user_by_email(db, normalized_email) is not None:
        raise EmailAlreadyExistsError("An account with this email already exists.")

    # Always assign the least-privileged role server-side; ignore client intent.
    user = User(
        email=normalized_email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=UserRole.CUSTOMER,
        is_active=True,
        team_id=None,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EmailAlreadyExistsError(
            "An account with this email already exists."
        ) from exc
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User:
    user = get_user_by_email(db, email)
    if user is None:
        verify_dummy_password(password)
        raise InvalidCredentialsError("Invalid email or password.")

    if not verify_password(password, user.password_hash) or not user.is_active:
        raise InvalidCredentialsError("Invalid email or password.")

    return user


def issue_access_token(user: User) -> Token:
    token = create_access_token(user_id=user.id, role=user.role)
    return Token(access_token=token, token_type="bearer")
