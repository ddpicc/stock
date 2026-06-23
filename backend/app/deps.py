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


def get_scan_token(x_scan_token: str | None = Header(default=None)) -> None:
    """Validate the X-Scan-Token header for protected scan endpoints.

    Disabled (no-op) when SCAN_TOKEN is empty in the config.
    """
    if not settings.scan_token:
        # Token check disabled; allow the request through.
        return
    if x_scan_token != settings.scan_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Scan-Token",
        )
