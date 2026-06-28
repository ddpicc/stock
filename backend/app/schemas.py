"""Pydantic request/response schemas for the public API."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthOut(BaseModel):
    status: Literal["ok"] = "ok"
    env: str


class StockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    market: str


class PriceBarOut(BaseModel):
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    net_amount: float


class ScoreHistoryPointOut(BaseModel):
    trade_date: date
    score: float = Field(..., ge=0, le=100)
    grade: Literal["quality", "watch", "weak"]
    trend_score: float
    momentum_score: float
    slope: float


class ScoreDataSummaryOut(BaseModel):
    bars_count: int
    latest_close: float
    change_pct: float | None = None
    volume: float
    amount: float
    net_amount: float
    net_amount_10d: float
    high_60d: float
    low_60d: float


class ScoreOut(BaseModel):
    """Single-stock latest persisted score plus recent score history."""

    code: str
    name: str
    market: str
    score: float = Field(..., ge=0, le=100)
    grade: Literal["quality", "watch", "weak"]
    factors: dict
    trade_date: date
    algorithm_version: str
    trend_score: float
    momentum_score: float
    slope: float
    data_sources: dict[str, str]
    score_history: list[ScoreHistoryPointOut] = []
    price_bars: list[PriceBarOut] = []
    data_summary: ScoreDataSummaryOut | None = None
    data_complete: bool = True
    exclusion_reason: str | None = None


class ScanTriggerOut(BaseModel):
    run_id: int
    status: str
    trade_date: date
    algorithm_version: str
    message: str


class ScanRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trade_date: date
    algorithm_version: str
    status: str
    total: int
    success_count: int
    excluded_count: int
    failed_count: int
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None


class ScanResultOut(BaseModel):
    code: str
    name: str
    market: str
    score: float
    grade: Literal["quality", "watch", "weak"]
    trend_score: float
    momentum_score: float
    slope: float
    trade_date: date
    algorithm_version: str


class ScanLatestOut(BaseModel):
    run: ScanRunOut | None
    results: list[ScanResultOut]
