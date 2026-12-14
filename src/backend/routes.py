"""Adună toate rutele API într-un singur loc."""
from fastapi import APIRouter

from src.backend.routers import access, documents, health, metrics, qa, search, upload

router = APIRouter()
router.include_router(health.router)
router.include_router(access.router)
router.include_router(search.router)
router.include_router(upload.router)
router.include_router(qa.router)
router.include_router(metrics.router)
router.include_router(documents.router)
