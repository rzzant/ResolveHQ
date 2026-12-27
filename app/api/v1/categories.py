from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.category import CategoryCreate, CategoryResponse, CategoryUpdate
from app.services.category_service import (
    CategoryConflictError,
    CategoryNotFoundError,
    create_category,
    deactivate_category,
    get_category,
    list_active_categories,
    update_category,
)

router = APIRouter(prefix="/categories", tags=["categories"])


@router.post(
    "",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers can create categories"},
        409: {"description": "Category name already exists"},
    },
)
def create_category_endpoint(
    payload: CategoryCreate,
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return create_category(db, payload)
    except CategoryConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get(
    "",
    response_model=list[CategoryResponse],
    responses={401: {"description": "Not authenticated"}},
)
def list_categories_endpoint(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_active_categories(db)


@router.get(
    "/{category_id}",
    response_model=CategoryResponse,
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Category not found"},
    },
)
def get_category_endpoint(
    category_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return get_category(db, category_id)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{category_id}",
    response_model=CategoryResponse,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers can update categories"},
        404: {"description": "Category not found"},
        409: {"description": "Category name already exists"},
    },
)
def update_category_endpoint(
    category_id: int,
    payload: CategoryUpdate,
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return update_category(db, category_id, payload)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except CategoryConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers can deactivate categories"},
        404: {"description": "Category not found"},
    },
)
def deactivate_category_endpoint(
    category_id: int,
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Response:
    try:
        deactivate_category(db, category_id)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
