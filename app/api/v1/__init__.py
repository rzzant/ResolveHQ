from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.categories import router as categories_router
from app.api.v1.comments import router as comments_router
from app.api.v1.reports import router as reports_router
from app.api.v1.teams import router as teams_router
from app.api.v1.tickets import router as tickets_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(tickets_router)
api_router.include_router(comments_router)
api_router.include_router(teams_router)
api_router.include_router(categories_router)
api_router.include_router(reports_router)

__all__ = ["api_router"]
