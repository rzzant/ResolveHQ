from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.rate_limit import limit_login, limit_register
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import Token, UserLogin, UserRegister
from app.schemas.user import UserResponse
from app.services.auth_service import (
    EmailAlreadyExistsError,
    InvalidCredentialsError,
    authenticate_user,
    issue_access_token,
    register_user,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_register)],
    responses={
        409: {"description": "Email is already registered"},
        422: {"description": "Validation error or forbidden extra field"},
        429: {"description": "Too many registration attempts"},
    },
)
def register(
    payload: UserRegister,
    db: Session = Depends(get_db),
) -> User:
    try:
        return register_user(db, payload)
    except EmailAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/login",
    response_model=Token,
    dependencies=[Depends(limit_login)],
    responses={
        401: {"description": "Invalid email or password"},
        429: {"description": "Too many login attempts"},
    },
)
def login(
    payload: UserLogin,
    db: Session = Depends(get_db),
) -> Token:
    try:
        user = authenticate_user(db, payload.email, payload.password)
    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return issue_access_token(user)


@router.get(
    "/me",
    response_model=UserResponse,
    responses={
        401: {"description": "Missing, invalid, or expired Bearer token"},
    },
)
def read_current_user(
    current_user: User = Depends(get_current_user),
) -> User:
    return current_user
