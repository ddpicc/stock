"""Shared FastAPI dependencies."""
from __future__ import annotations

from collections.abc import Generator

from fastapi import Header, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db as _get_db


def get_db() -> Generator[Session, None, None]:
    """Yield a DB session (re-exported from app.database for convenience)."""
    yield from _get_db()


def require_scan_token(x_scan_token: str | None = Header(default=None)) -> None:
    """Protect scan trigger endpoints called by external cron."""
    if not settings.scan_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="未配置 SCAN_TOKEN，无法触发市场扫描",
        )
    if x_scan_token != settings.scan_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="扫描 Token 无效",
        )
