"""Full-market scan orchestration using Tushare batch data."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.algorithm.engine import DailyInput, ScoringInput
from app.config import settings
from app.models import ScanResult, ScanRun, Stock
from app.services import factor, tushare_client
from app.services.errors import DataIncompleteError, DataSourceError

logger = logging.getLogger(__name__)

SCAN_SOURCES = {
    "market": "tushare_daily_adj_factor",
    "money_flow": tushare_client.SOURCE,
}


@dataclass
class ScanInputBundle:
    stock: dict[str, Any]
    rows: tuple[DailyInput, ...]


def latest_completed_run(db: Session) -> ScanRun | None:
    return (
        db.query(ScanRun)
        .filter(ScanRun.status == "done")
        .order_by(desc(ScanRun.trade_date), desc(ScanRun.finished_at))
        .first()
    )


def top_results(db: Session, run_id: int, limit: int) -> list[ScanResult]:
    return (
        db.query(ScanResult)
        .filter(
            ScanResult.run_id == run_id,
            ScanResult.status == "scored",
            ScanResult.score.isnot(None),
        )
        .order_by(desc(ScanResult.score), ScanResult.stock_code.asc())
        .limit(limit)
        .all()
    )


def recent_runs(db: Session, limit: int = 20) -> list[ScanRun]:
    return (
        db.query(ScanRun)
        .order_by(desc(ScanRun.started_at))
        .limit(limit)
        .all()
    )


def run_daily_scan(db: Session) -> ScanRun:
    """Run or return the idempotent scan for the latest trading day."""
    trade_dates = _scan_trade_dates()
    trade_date = trade_dates[-1]
    existing = (
        db.query(ScanRun)
        .filter(
            ScanRun.trade_date == trade_date,
            ScanRun.algorithm_version == settings.algorithm_version,
        )
        .one_or_none()
    )
    if existing and existing.status in {"running", "done"}:
        return existing

    run = existing or ScanRun(
        trade_date=trade_date,
        algorithm_version=settings.algorithm_version,
        data_sources=SCAN_SOURCES,
    )
    run.status = "running"
    run.error = None
    run.started_at = datetime.now(timezone.utc)
    run.finished_at = None
    run.data_sources = SCAN_SOURCES
    run.total = 0
    run.success_count = 0
    run.excluded_count = 0
    run.failed_count = 0
    if existing is None:
        db.add(run)
    else:
        db.query(ScanResult).filter(ScanResult.run_id == run.id).delete()
    db.commit()
    db.refresh(run)

    try:
        bundles = _build_scan_inputs(trade_dates)
        run.total = len(bundles)
        results: list[ScanResult] = []
        for bundle in bundles:
            results.append(_score_bundle(run, bundle))

        run.success_count = sum(1 for item in results if item.status == "scored")
        run.excluded_count = sum(1 for item in results if item.status == "excluded")
        run.failed_count = sum(1 for item in results if item.status == "failed")
        run.status = "done"
        run.finished_at = datetime.now(timezone.utc)
        db.add_all(results)
        _upsert_scan_stocks(db, [bundle.stock for bundle in bundles])
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:  # noqa: BLE001
        logger.exception("market scan failed: run=%s", run.id)
        run.status = "failed"
        run.error = str(exc)[:2000]
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run


def _scan_trade_dates() -> list[date]:
    end = date.today()
    start = end - timedelta(days=settings.scan_history_days)
    dates = tushare_client.get_trade_dates(start, end)
    if not dates:
        raise DataSourceError("Tushare 未返回可用交易日")
    return dates


def _build_scan_inputs(trade_dates: list[date]) -> list[ScanInputBundle]:
    stocks = [
        item
        for item in tushare_client.get_stock_basic()
        if _is_scan_candidate(item)
    ]
    stock_by_ts_code = {item["ts_code"]: item for item in stocks}
    daily_by_stock: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
    adj_by_stock: dict[str, dict[date, float]] = defaultdict(dict)
    flow_by_stock: dict[str, dict[date, float]] = defaultdict(dict)

    for trade_date in trade_dates:
        for row in tushare_client.get_daily_by_trade_date(trade_date):
            if row["ts_code"] in stock_by_ts_code:
                daily_by_stock[row["ts_code"]][trade_date] = row
        for row in tushare_client.get_adj_factor_by_trade_date(trade_date):
            if row["ts_code"] in stock_by_ts_code:
                adj_by_stock[row["ts_code"]][trade_date] = row["adj_factor"]
        for row in tushare_client.get_money_flow_by_trade_date(trade_date):
            if row["ts_code"] in stock_by_ts_code:
                flow_by_stock[row["ts_code"]][trade_date] = row["net_amount"]

    bundles: list[ScanInputBundle] = []
    for ts_code, stock in stock_by_ts_code.items():
        latest_adj = _latest_adj_factor(adj_by_stock[ts_code], trade_dates)
        rows = _aligned_rows(
            trade_dates,
            daily_by_stock[ts_code],
            adj_by_stock[ts_code],
            flow_by_stock[ts_code],
            latest_adj,
        )
        bundles.append(ScanInputBundle(stock=stock, rows=tuple(rows)))
    return bundles


def _is_scan_candidate(stock: dict[str, Any]) -> bool:
    ts_code = str(stock.get("ts_code") or "")
    return ts_code.endswith((".SH", ".SZ", ".BJ"))


def _latest_adj_factor(
    factors: dict[date, float], trade_dates: list[date]
) -> float | None:
    for trade_date in reversed(trade_dates):
        factor = factors.get(trade_date)
        if factor and factor > 0:
            return factor
    return None


def _aligned_rows(
    trade_dates: list[date],
    daily_rows: dict[date, dict[str, Any]],
    adj_factors: dict[date, float],
    flows: dict[date, float],
    latest_adj: float | None,
) -> list[DailyInput]:
    if not latest_adj:
        return []
    rows: list[DailyInput] = []
    for trade_date in trade_dates:
        daily = daily_rows.get(trade_date)
        adj = adj_factors.get(trade_date)
        flow = flows.get(trade_date)
        if not daily or not adj or flow is None:
            continue
        ratio = adj / latest_adj
        rows.append(
            DailyInput(
                trade_date=trade_date,
                open=daily["open"] * ratio,
                high=daily["high"] * ratio,
                low=daily["low"] * ratio,
                close=daily["close"] * ratio,
                volume=daily["volume"],
                amount=daily["amount"],
                net_amount=flow,
            )
        )
    return rows


def _score_bundle(run: ScanRun, bundle: ScanInputBundle) -> ScanResult:
    stock = bundle.stock
    code = stock["code"]
    stock_name = str(stock.get("name") or "")
    base = {
        "run_id": run.id,
        "stock_code": code,
        "stock_name": stock_name,
        "market": stock.get("market") or "",
        "trade_date": run.trade_date,
        "algorithm_version": run.algorithm_version,
        "data_sources": SCAN_SOURCES,
    }
    try:
        normalized_name = stock_name.upper()
        if "ST" in normalized_name or "退" in stock_name:
            return ScanResult(
                **base,
                status="excluded",
                exclusion_reason="名称含ST或退，按扫描规则剔除",
            )
        if len(bundle.rows) < 79:
            raise DataIncompleteError(
                f"行情与资金流对齐后仅 {len(bundle.rows)} 个交易日，至少需要79日"
            )
        result = factor.compute_from_input(
            ScoringInput(
                code=code,
                symbol=stock["ts_code"],
                name=stock.get("name") or "",
                listing_date=_parse_list_date(stock.get("list_date")),
                is_st="ST" in str(stock.get("name") or "").upper(),
                rows=bundle.rows,
            )
        )
        status = "excluded" if result.exclusion_reason else "scored"
        return ScanResult(
            **base,
            status=status,
            score=result.score,
            grade=result.grade,
            trend_score=result.trend_score,
            momentum_score=result.momentum_score,
            slope=result.slope,
            exclusion_reason=result.exclusion_reason,
            factors=result.factors,
        )
    except DataIncompleteError as exc:
        return ScanResult(**base, status="excluded", exclusion_reason=str(exc))
    except ValueError as exc:
        return ScanResult(**base, status="excluded", exclusion_reason=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("scan stock failed: %s", code)
        return ScanResult(**base, status="failed", exclusion_reason=str(exc)[:1000])


def _parse_list_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value).replace("-", "")
    try:
        return datetime.strptime(text[:8], "%Y%m%d").date()
    except ValueError:
        return None


def _upsert_scan_stocks(db: Session, stocks: list[dict[str, Any]]) -> None:
    for item in stocks:
        stock = db.get(Stock, item["code"])
        if stock is None:
            stock = Stock(code=item["code"], symbol=item["ts_code"])
            db.add(stock)
        stock.symbol = item["ts_code"]
        stock.name = item.get("name") or ""
        stock.market = item.get("market") or ""
        stock.listing_date = _parse_list_date(item.get("list_date"))
        stock.is_st = "ST" in stock.name.upper()
        stock.metadata_source = "tushare_stock_basic"
