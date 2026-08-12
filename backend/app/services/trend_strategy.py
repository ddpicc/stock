"""Persistence and full-market orchestration for the independent 100004-v1 strategy."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.algorithm.trend_trading_100004 import (
    ALGORITHM_VERSION,
    StrategyResult,
    StrategyState as EngineState,
    evaluate_day,
    replay,
)
from app.config import settings
from app.models import Stock, StrategyRun, StrategySignal, StrategyState
from app.services import market_data, tushare_client


def latest_completed_run(db: Session) -> StrategyRun | None:
    return (
        db.query(StrategyRun)
        .filter(StrategyRun.algorithm_version == ALGORITHM_VERSION, StrategyRun.status == "done")
        .order_by(desc(StrategyRun.trade_date), desc(StrategyRun.id))
        .first()
    )


def completed_run_for_date(db: Session, trade_date: date | None = None) -> StrategyRun | None:
    query = db.query(StrategyRun).filter(
        StrategyRun.algorithm_version == ALGORITHM_VERSION,
        StrategyRun.status == "done",
    )
    if trade_date is not None:
        query = query.filter(StrategyRun.trade_date == trade_date)
    return query.order_by(desc(StrategyRun.trade_date), desc(StrategyRun.id)).first()


def get_run(db: Session, run_id: int) -> StrategyRun | None:
    return db.get(StrategyRun, run_id)


def latest_signals(db: Session, run_id: int, action: str | None = None, limit: int = 50) -> list[StrategySignal]:
    query = db.query(StrategySignal).filter(StrategySignal.run_id == run_id)
    if action:
        query = query.filter(StrategySignal.action == action)
    return query.order_by(StrategySignal.stock_code.asc()).limit(limit).all()


def latest_signal_for_stock(db: Session, code: str) -> StrategySignal | None:
    return (
        db.query(StrategySignal)
        .filter(StrategySignal.stock_code == code, StrategySignal.algorithm_version == ALGORITHM_VERSION)
        .order_by(desc(StrategySignal.trade_date), desc(StrategySignal.id))
        .first()
    )


def signal_history(db: Session, code: str, limit: int = 60) -> list[StrategySignal]:
    return (
        db.query(StrategySignal)
        .filter(StrategySignal.stock_code == code, StrategySignal.algorithm_version == ALGORITHM_VERSION)
        .order_by(desc(StrategySignal.trade_date), desc(StrategySignal.id))
        .limit(limit)
        .all()
    )


def run_latest_market(db: Session) -> StrategyRun:
    dates = _strategy_trade_dates()
    trade_date = dates[-1]
    bundles = _build_strategy_inputs(dates)
    stock_map = _prepare_stock_map(db, [bundle.stock for bundle in bundles])
    return run_for_bundles(db, trade_date, bundles, stock_map)


def run_for_bundles(db: Session, trade_date: date, bundles, stock_map: dict[str, Stock]) -> StrategyRun:
    """Persist 100004 results from market data already fetched by the main scan."""
    existing = (
        db.query(StrategyRun)
        .filter(StrategyRun.trade_date == trade_date, StrategyRun.algorithm_version == ALGORITHM_VERSION)
        .one_or_none()
    )
    if existing and existing.status == "done":
        return existing
    run = existing or StrategyRun(trade_date=trade_date, algorithm_version=ALGORITHM_VERSION)
    if existing is None:
        db.add(run)
    else:
        db.query(StrategySignal).filter(StrategySignal.run_id == run.id).delete()
    run.status, run.error, run.started_at, run.finished_at = "running", None, datetime.now(timezone.utc), None
    for field in ("total", "success_count", "open_count", "add_count", "reduce_count", "close_count", "hold_count", "unavailable_count"):
        setattr(run, field, 0)
    db.commit()
    db.refresh(run)

    try:
        db.flush()
        states = _state_map(db, stock_map.keys())
        run.total = len(bundles)
        for bundle in bundles:
            stock = stock_map[bundle.stock["code"]]
            result = _evaluate_bundle(bundle.rows, states.get(stock.code))
            db.add(_signal(run, stock, result))
            if result.action != "unavailable":
                state = _upsert_state(db, stock.code, result)
                states[stock.code] = state
                run.success_count += 1
            else:
                run.unavailable_count += 1
            counter = f"{result.action}_count"
            if hasattr(run, counter):
                setattr(run, counter, getattr(run, counter) + 1)
        run.status, run.finished_at = "done", datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        run = db.get(StrategyRun, run.id)
        if run is None:
            raise
        run.status, run.error, run.finished_at = "failed", str(exc)[:2000], datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run


def _evaluate_bundle(rows, state: StrategyState | None) -> StrategyResult:
    if not rows:
        return evaluate_day(tuple(), EngineState())
    if state is None or state.state_date >= rows[-1].trade_date:
        history = replay(tuple(rows))
        return history[-1] if history else evaluate_day(tuple(rows), EngineState())
    return evaluate_day(tuple(rows), _engine_state(state))


def _strategy_trade_dates() -> list[date]:
    end = date.today()
    start = end - timedelta(days=settings.scan_history_days)
    dates = tushare_client.get_trade_dates(start, end)
    if not dates:
        raise ValueError("Tushare 未返回可用交易日")
    return dates


class _Bundle:
    def __init__(self, stock: dict[str, Any], rows) -> None:
        self.stock = stock
        self.rows = rows


def _build_strategy_inputs(trade_dates: list[date]) -> list[_Bundle]:
    """Assemble only the OHLCV required by 100004; no money-flow dependency."""
    stocks = [
        item for item in tushare_client.get_stock_basic()
        if str(item.get("ts_code") or "").endswith((".SH", ".SZ", ".BJ"))
    ]
    stock_by_symbol = {item["ts_code"]: item for item in stocks}
    daily_by_stock: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
    adj_by_stock: dict[str, dict[date, float]] = defaultdict(dict)
    for trade_date in trade_dates:
        for row in tushare_client.get_daily_by_trade_date(trade_date):
            if row["ts_code"] in stock_by_symbol:
                daily_by_stock[row["ts_code"]][trade_date] = row
        for row in tushare_client.get_adj_factor_by_trade_date(trade_date):
            if row["ts_code"] in stock_by_symbol:
                adj_by_stock[row["ts_code"]][trade_date] = row["adj_factor"]
    bundles: list[_Bundle] = []
    zero_flows = {trade_date: 0.0 for trade_date in trade_dates}
    for symbol, stock in stock_by_symbol.items():
        factors = adj_by_stock[symbol]
        latest = market_data.latest_adj_factor(factors, trade_dates)
        rows = market_data.aligned_rows(
            trade_dates,
            daily_by_stock[symbol],
            factors,
            zero_flows,
            latest,
        )
        bundles.append(_Bundle(stock, tuple(rows)))
    return bundles


def _prepare_stock_map(db: Session, stocks: list[dict[str, Any]]) -> dict[str, Stock]:
    codes = [item["code"] for item in stocks]
    existing = db.query(Stock).filter(Stock.code.in_(codes)).all() if codes else []
    stock_map = {stock.code: stock for stock in existing}
    for item in stocks:
        stock = stock_map.get(item["code"])
        if stock is None:
            stock = Stock(code=item["code"], symbol=item["ts_code"])
            db.add(stock)
            stock_map[stock.code] = stock
        stock.symbol = item["ts_code"]
        stock.name = item.get("name") or ""
        stock.market = item.get("market") or ""
        stock.is_st = "ST" in stock.name.upper()
        stock.metadata_source = "tushare_stock_basic"
    return stock_map


def _state_map(db: Session, codes: Iterable[str]) -> dict[str, StrategyState]:
    code_list = list(codes)
    if not code_list:
        return {}
    rows = (
        db.query(StrategyState)
        .filter(StrategyState.algorithm_version == ALGORITHM_VERSION, StrategyState.stock_code.in_(code_list))
        .all()
    )
    return {row.stock_code: row for row in rows}


def _engine_state(row: StrategyState) -> EngineState:
    cooldown = row.cooldown_remaining or {}
    dates = row.last_buy_dates or {}
    return EngineState(
        position=row.position,
        average_cost=row.average_cost,
        cooldown_remaining=tuple(int(cooldown.get(str(index), 0)) for index in (1, 2, 3)),
        last_buy_dates=tuple(date.fromisoformat(dates[str(index)]) if dates.get(str(index)) else None for index in (1, 2, 3)),
        state_date=row.state_date,
    )


def _upsert_state(db: Session, code: str, result: StrategyResult) -> StrategyState:
    row = (
        db.query(StrategyState)
        .filter(StrategyState.stock_code == code, StrategyState.algorithm_version == ALGORITHM_VERSION)
        .one_or_none()
    )
    if row is None:
        row = StrategyState(stock_code=code, algorithm_version=ALGORITHM_VERSION, state_date=result.trade_date)
        db.add(row)
    row.state_date = result.state.state_date or result.trade_date
    row.position = result.state.position
    row.average_cost = result.state.average_cost
    row.cooldown_remaining = {str(index): value for index, value in enumerate(result.state.cooldown_remaining, 1)}
    row.last_buy_dates = {str(index): value.isoformat() if value else None for index, value in enumerate(result.state.last_buy_dates, 1)}
    return row


def _signal(run: StrategyRun, stock: Stock, result: StrategyResult) -> StrategySignal:
    return StrategySignal(
        run_id=run.id,
        stock_code=stock.code,
        stock_name=stock.name,
        market=stock.market,
        trade_date=result.trade_date,
        algorithm_version=ALGORITHM_VERSION,
        action=result.action,
        position_delta=result.position_delta,
        position_after=result.position_after,
        average_cost_after=result.average_cost_after,
        entry_level=result.entry_level,
        sell_rule=result.sell_rule,
        environment_allowed=result.environment_allowed,
        details=result.details,
    )
