from fastapi import APIRouter

from app.api.routers import health, webhook

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(webhook.router)
