"""API router aggregation."""
from __future__ import annotations

from fastapi import APIRouter

from app.api import scan, stocks

api_router = APIRouter(prefix="/api")
api_router.include_router(stocks.router)
api_router.include_router(scan.router)
