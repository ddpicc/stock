"""Pydantic request/response schemas for the public API."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthOut(BaseModel):
    status: Literal["ok"] = "ok"
    env: str


class StockOut(BaseModel):
    code: str
    name: str
    market: str

    class Config:
        from_attributes = True


class ScoreOut(BaseModel):
    """Single-stock score result (computed on the fly, not persisted)."""

    code: str
    name: str
    market: str
    score: float = Field(..., ge=0, le=100)
    grade: Literal["quality", "watch"]
    factors: dict
    priced_at: datetime | None = None


class ScanResultOut(BaseModel):
    stock_code: str
    stock_name: str
    score: float
    grade: Literal["quality", "watch"]
    factors: dict

    class Config:
        from_attributes = True


class ScanRunOut(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: Literal["running", "done", "failed"]
    total: int
    quality_count: int
    error: str | None = None

    class Config:
        from_attributes = True


class ScanRunDetailOut(ScanRunOut):
    """Run metadata plus the (paginated) list of quality stocks."""

    results: list[ScanResultOut]


class ScanTriggerOut(BaseModel):
    """Returned immediately when a scan is kicked off."""

    run_id: int
    status: str
    message: str
