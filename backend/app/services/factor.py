"""Application-facing scoring service without data-source coupling."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.algorithm import ScoringInput, score
from app.models import FactorSnapshot, Stock
from app.services import market_data, tushare_client


@dataclass
class FactorResult:
    """Output of the factor model for a single stock."""

    score: float
    grade: str
    trade_date: date
    algorithm_version: str
    trend_score: float
    momentum_score: float
    slope: float
    factors: dict[str, Any] = field(default_factory=dict)
    exclusion_reason: str | None = None


def compute_from_input(data: ScoringInput) -> FactorResult:
    result = score(data)
    return FactorResult(
        score=result.score,
        grade=result.grade,
        trade_date=result.trade_date,
        algorithm_version=result.algorithm_version,
        trend_score=result.trend_score,
        momentum_score=result.momentum_score,
        slope=result.slope,
        factors=result.details,
        exclusion_reason=result.exclusion_reason,
    )


def compute_for_stock(db: Session, stock: Stock) -> FactorResult:
    return compute_from_input(market_data.build_scoring_input(db, stock))


def persist_snapshot(db: Session, stock: Stock, result: FactorResult) -> None:
    existing = (
        db.query(FactorSnapshot)
        .filter(
            FactorSnapshot.stock_code == stock.code,
            FactorSnapshot.trade_date == result.trade_date,
            FactorSnapshot.algorithm_version == result.algorithm_version,
        )
        .one_or_none()
    )
    snapshot = existing or FactorSnapshot(
        stock_code=stock.code,
        trade_date=result.trade_date,
        algorithm_version=result.algorithm_version,
    )
    if existing is None:
        db.add(snapshot)
    snapshot.score = result.score
    snapshot.grade = result.grade
    snapshot.trend_score = result.trend_score
    snapshot.momentum_score = result.momentum_score
    snapshot.slope = result.slope
    snapshot.details = result.factors
    snapshot.market_source = "tickflow"
    snapshot.money_flow_source = tushare_client.SOURCE
