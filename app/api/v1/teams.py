from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.team import (
    TeamCreate,
    TeamDetailResponse,
    TeamMemberAdd,
    TeamResponse,
    TeamUpdate,
)
from app.schemas.user import UserPublicResponse
from app.services.team_service import (
    TeamBadRequestError,
    TeamConflictError,
    TeamNotFoundError,
    TeamPermissionError,
    TeamUserNotFoundError,
    add_team_member,
    create_team,
    get_team_detail_for_user,
    list_teams_for_user,
    remove_team_member,
    update_team,
)

router = APIRouter(prefix="/teams", tags=["teams"])


@router.post(
    "",
    response_model=TeamResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers without a team can create a team"},
        409: {"description": "Team name already exists"},
    },
)
def create_team_endpoint(
    payload: TeamCreate,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return create_team(db, manager, payload)
    except TeamPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except TeamConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get(
    "",
    response_model=list[TeamResponse],
    responses={401: {"description": "Not authenticated"}},
)
def list_teams_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_teams_for_user(db, current_user)


@router.get(
    "/{team_id}",
    response_model=TeamDetailResponse,
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Team not found"},
    },
)
def get_team_endpoint(
    team_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TeamDetailResponse:
    try:
        team, members = get_team_detail_for_user(db, team_id, current_user)
    except TeamNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return TeamDetailResponse(
        id=team.id,
        name=team.name,
        description=team.description,
        created_at=team.created_at,
        updated_at=team.updated_at,
        members=[UserPublicResponse.model_validate(m) for m in members],
    )


@router.patch(
    "/{team_id}",
    response_model=TeamResponse,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Managers can only update their own team"},
        404: {"description": "Team not found"},
        409: {"description": "Team name already exists"},
    },
)
def update_team_endpoint(
    team_id: int,
    payload: TeamUpdate,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return update_team(db, team_id, manager, payload)
    except TeamNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TeamPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except TeamConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/{team_id}/members",
    response_model=UserPublicResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Managers can only manage their own team"},
        404: {"description": "Team or user not found"},
        409: {"description": "User already belongs to this or another team"},
    },
)
def add_team_member_endpoint(
    team_id: int,
    payload: TeamMemberAdd,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return add_team_member(db, team_id, manager, payload.user_id)
    except (TeamNotFoundError, TeamUserNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TeamPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except TeamConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.delete(
    "/{team_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"description": "Manager cannot remove themselves"},
        401: {"description": "Not authenticated"},
        403: {"description": "Managers can only manage their own team"},
        404: {"description": "Team or member not found"},
    },
)
def remove_team_member_endpoint(
    team_id: int,
    user_id: int,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Response:
    try:
        remove_team_member(db, team_id, manager, user_id)
    except (TeamNotFoundError, TeamUserNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TeamBadRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except TeamPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
