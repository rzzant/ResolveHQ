from sqlalchemy import asc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.category import Category
from app.schemas.category import CategoryCreate, CategoryUpdate


class CategoryNotFoundError(Exception):
    """Raised when a category does not exist."""


class CategoryConflictError(Exception):
    """Raised when a category name already exists."""


def create_category(db: Session, payload: CategoryCreate) -> Category:
    existing = db.execute(
        select(Category).where(Category.name == payload.name)
    ).scalar_one_or_none()
    if existing is not None:
        raise CategoryConflictError("A category with this name already exists.")

    category = Category(
        name=payload.name,
        description=payload.description,
        is_active=True,
    )
    db.add(category)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise CategoryConflictError(
            "A category with this name already exists."
        ) from exc

    db.refresh(category)
    return category


def list_active_categories(db: Session) -> list[Category]:
    stmt = (
        select(Category)
        .where(Category.is_active.is_(True))
        .order_by(asc(Category.name), asc(Category.id))
    )
    return list(db.execute(stmt).scalars().all())


def get_category(db: Session, category_id: int) -> Category:
    category = db.get(Category, category_id)
    if category is None:
        raise CategoryNotFoundError("Category not found.")
    return category


def update_category(
    db: Session,
    category_id: int,
    payload: CategoryUpdate,
) -> Category:
    category = get_category(db, category_id)
    provided = payload.model_fields_set

    if "name" in provided and payload.name is not None and payload.name != category.name:
        dup = db.execute(
            select(Category).where(
                Category.name == payload.name,
                Category.id != category_id,
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise CategoryConflictError("A category with this name already exists.")
        category.name = payload.name

    if "description" in provided:
        category.description = payload.description

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise CategoryConflictError(
            "A category with this name already exists."
        ) from exc

    db.refresh(category)
    return category


def deactivate_category(db: Session, category_id: int) -> None:
    category = get_category(db, category_id)
    if not category.is_active:
        return
    category.is_active = False
    db.commit()
