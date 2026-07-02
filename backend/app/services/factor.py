"""Application-facing scoring service without data-source coupling."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.algorithm import ScoringInput, score
from app.config import settings
from app.models import FactorSnapshot, Stock
from app.services import tushare_client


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


@dataclass(frozen=True)
class SnapshotSources:
    market: str = tushare_client.MARKET_SOURCE
    money_flow: str = tushare_client.SOURCE


DEFAULT_SNAPSHOT_SOURCES = SnapshotSources()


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
    from app.services import market_data

    return compute_from_input(market_data.build_scoring_input(db, stock))


def persist_snapshot(
    db: Session,
    stock: Stock,
    result: FactorResult,
    sources: SnapshotSources = DEFAULT_SNAPSHOT_SOURCES,
    existing: FactorSnapshot | None = None,
) -> FactorSnapshot:
    if existing is None:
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
    snapshot.market_source = sources.market
    snapshot.money_flow_source = sources.money_flow
    return snapshot


def get_latest_snapshot(
    db: Session,
    stock_code: str,
    algorithm_version: str | None = None,
) -> FactorSnapshot | None:
    version = algorithm_version or settings.algorithm_version
    return (
        db.query(FactorSnapshot)
        .filter(
            FactorSnapshot.stock_code == stock_code,
            FactorSnapshot.algorithm_version == version,
        )
        .order_by(FactorSnapshot.trade_date.desc())
        .first()
    )


def list_snapshot_history(
    db: Session,
    stock_code: str,
    algorithm_version: str | None = None,
    limit: int | None = None,
    start_date: date | None = None,
) -> list[FactorSnapshot]:
    version = algorithm_version or settings.algorithm_version
    query = db.query(FactorSnapshot).filter(
        FactorSnapshot.stock_code == stock_code,
        FactorSnapshot.algorithm_version == version,
    )
    if start_date is not None:
        query = query.filter(FactorSnapshot.trade_date >= start_date)
    query = query.order_by(FactorSnapshot.trade_date.asc())
    rows = query.all()
    if limit is not None and len(rows) > limit:
        return rows[-limit:]
    return rows
