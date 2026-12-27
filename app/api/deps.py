from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import TokenValidationError, decode_access_token
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.services.auth_service import get_user_by_id

# HTTPBearer matches JSON-based POST /api/v1/auth/login and gives Swagger a
# clean Bearer token input without requiring form-encoded username/password.
bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _unauthorized(detail: str = "Could not validate credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers=_UNAUTHORIZED_HEADERS,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Not authenticated")

    try:
        token_data = decode_access_token(credentials.credentials)
    except TokenValidationError:
        raise _unauthorized("Invalid or expired token")

    user = get_user_by_id(db, token_data.user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Could not validate credentials")

    return user


def require_roles(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Dependency factory enforcing role-based access control (HTTP 403)."""
    allowed = frozenset(allowed_roles)

    def _role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user

    return _role_checker


require_customer = require_roles(UserRole.CUSTOMER)
require_agent = require_roles(UserRole.AGENT)
require_manager = require_roles(UserRole.MANAGER)
require_staff = require_roles(UserRole.AGENT, UserRole.MANAGER)
