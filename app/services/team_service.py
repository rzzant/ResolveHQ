from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.team import Team
from app.models.user import User
from app.schemas.team import TeamCreate, TeamUpdate


class TeamNotFoundError(Exception):
    """Raised when a team does not exist or is not visible to the caller."""


class TeamConflictError(Exception):
    """Raised on duplicate team name or invalid/duplicate membership."""


class TeamPermissionError(Exception):
    """Raised when a user attempts to create or modify an unauthorized team."""


class TeamUserNotFoundError(Exception):
    """Raised when the target user does not exist or is inactive."""


class TeamBadRequestError(Exception):
    """Raised for invalid team management operations."""


def create_team(
    db: Session,
    manager: User,
    payload: TeamCreate,
) -> Team:
    # Because User.team_id is one-team-per-user, a manager who already belongs
    # to a team cannot create and simultaneously own a second team.
    if manager.team_id is not None:
        raise TeamPermissionError("Manager already belongs to a team.")

    existing = db.execute(
        select(Team).where(Team.name == payload.name)
    ).scalar_one_or_none()
    if existing is not None:
        raise TeamConflictError("A team with this name already exists.")

    team = Team(name=payload.name, description=payload.description)
    db.add(team)
    try:
        db.flush()
        # Attach the creating manager atomically in the same transaction.
        manager.team_id = team.id
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise TeamConflictError("A team with this name already exists.") from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(team)
    return team


def list_teams_for_user(db: Session, current_user: User) -> list[Team]:
    if current_user.team_id is None:
        return []
    team = db.get(Team, current_user.team_id)
    return [team] if team is not None else []


def get_team_detail_for_user(
    db: Session,
    team_id: int,
    current_user: User,
) -> tuple[Team, list[User]]:
    if current_user.team_id != team_id:
        raise TeamNotFoundError("Team not found.")

    team = db.get(Team, team_id)
    if team is None:
        raise TeamNotFoundError("Team not found.")

    members = list(
        db.execute(
            select(User)
            .where(User.team_id == team_id, User.is_active.is_(True))
            .order_by(User.id)
        )
        .scalars()
        .all()
    )
    return team, members


def _require_managed_team(db: Session, team_id: int, manager: User) -> Team:
    team = db.get(Team, team_id)
    if team is None:
        raise TeamNotFoundError("Team not found.")
    if manager.team_id != team_id:
        raise TeamPermissionError("Managers can only manage their own team.")
    return team


def update_team(
    db: Session,
    team_id: int,
    manager: User,
    payload: TeamUpdate,
) -> Team:
    team = _require_managed_team(db, team_id, manager)
    provided = payload.model_fields_set

    if "name" in provided and payload.name is not None and payload.name != team.name:
        dup = db.execute(
            select(Team).where(Team.name == payload.name, Team.id != team_id)
        ).scalar_one_or_none()
        if dup is not None:
            raise TeamConflictError("A team with this name already exists.")
        team.name = payload.name

    if "description" in provided:
        team.description = payload.description

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise TeamConflictError("A team with this name already exists.") from exc

    db.refresh(team)
    return team


def add_team_member(
    db: Session,
    team_id: int,
    manager: User,
    user_id: int,
) -> User:
    _require_managed_team(db, team_id, manager)

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise TeamUserNotFoundError("User not found.")

    if user.team_id == team_id:
        raise TeamConflictError("User is already a member of this team.")
    if user.team_id is not None:
        raise TeamConflictError("User already belongs to another team.")

    user.team_id = team_id
    db.commit()
    db.refresh(user)
    return user


def remove_team_member(
    db: Session,
    team_id: int,
    manager: User,
    user_id: int,
) -> None:
    _require_managed_team(db, team_id, manager)

    if user_id == manager.id:
        raise TeamBadRequestError("Manager cannot remove themselves from the team.")

    user = db.get(User, user_id)
    if user is None or user.team_id != team_id:
        raise TeamUserNotFoundError("User is not a member of this team.")

    user.team_id = None
    db.commit()
