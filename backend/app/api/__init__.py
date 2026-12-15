"""API router aggregation."""
from __future__ import annotations

from fastapi import APIRouter

from app.api import recommendations, scan, stocks, strategy

api_router = APIRouter(prefix="/api")
api_router.include_router(stocks.router)
api_router.include_router(scan.router)
api_router.include_router(strategy.router)
api_router.include_router(recommendations.router)
