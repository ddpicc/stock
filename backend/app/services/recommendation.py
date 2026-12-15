"""Build and evaluate recommendation events from stored scan history."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
import threading
import time
from typing import Iterable, Sequence

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.config import settings

from app.algorithm.recommendation_performance import (
    DEFAULT_ALPHA,
    DEFAULT_WINDOWS,
    EventPerformance,
    GroupStats,
    PerformanceSummary,
    PriceBar,
    RecommendationEvent,
    evaluate_event,
    summarize_group,
    alpha_star,
)
from app.models import (
    PriceHistory,
    PriceSyncDay,
    ScanResult,
    ScanRun,
    Stock,
    StrategyRun,
    StrategySignal,
)
from app.services import tushare_client

logger = logging.getLogger(__name__)

ALGORITHM_100002 = "100002"
ALGORITHM_100003 = "100003"
ALGORITHM_100004 = "100004"
SIGNAL_QUALITY = "优质"
SIGNAL_BUY = "买入触发"
SIGNAL_TURNING = "红色拐点"
SIGNAL_BOTH = "双重信号"
SIGNAL_OPEN = "首次建仓"
SIGNAL_ADD = "加仓"
COMPOSITE_SIGNAL = "均线多头+MACD红箭头"
WINDOW_ORDER = DEFAULT_WINDOWS


@dataclass(frozen=True)
class EventSeed:
    algorithm: str
    signal_type: str
    stock_code: str
    stock_name: str
    trade_date: date
    event_kind: str = ""
    composite: bool = False

    @property
    def event_id(self) -> str:
        suffix = f":{self.event_kind}" if self.event_kind else ""
        return (
            f"{self.algorithm}:{self.signal_type}{suffix}:"
            f"{self.stock_code}:{self.trade_date.isoformat()}"
        )


def _bare_code(ts_code: str) -> str:
    return ts_code.split(".", 1)[0]


def _trade_calendar(start: date, end: date) -> list[date]:
    """Trading dates up to today; future dates are not needed for evaluation."""
    today = date.today()
    if end > today:
        end = today
    if start > end:
        return []
    return tushare_client.get_trade_dates(start, end)


def load_event_seeds(
    db: Session, start_date: date, end_date: date
) -> list[EventSeed]:
    """Derive recommendation events from historical scan/strategy results."""
    runs = (
        db.query(ScanRun)
        .filter(
            ScanRun.status == "done",
            ScanRun.trade_date <= end_date,
        )
        .order_by(ScanRun.trade_date.asc(), ScanRun.id.asc())
        .all()
    )
    if not runs:
        return []

    prior_run = (
        db.query(ScanRun)
        .filter(ScanRun.status == "done", ScanRun.trade_date < start_date)
        .order_by(desc(ScanRun.trade_date), desc(ScanRun.id))
        .first()
    )
    previous_grade: dict[str, str] = {}
    if prior_run is not None:
        prior_rows = (
            db.query(
                ScanResult.stock_code,
                ScanResult.grade,
                ScanResult.status,
            )
            .filter(ScanResult.run_id == prior_run.id)
            .all()
        )
        previous_grade = {
            row.stock_code: row.grade or ""
            for row in prior_rows
            if row.status == "scored"
        }

    strategy_runs = (
        db.query(StrategyRun)
        .filter(
            StrategyRun.status == "done",
            StrategyRun.trade_date <= end_date,
        )
        .order_by(StrategyRun.trade_date.asc(), StrategyRun.id.asc())
        .all()
    )
    strategy_by_date = {run.trade_date: run for run in strategy_runs}

    seeds: list[EventSeed] = []
    double_keys: set[tuple[str, date]] = set()
    open_keys: set[tuple[str, date]] = set()

    for run in runs:
        if run.trade_date < start_date:
            continue
        rows = (
            db.query(
                ScanResult.stock_code,
                ScanResult.stock_name,
                ScanResult.grade,
                ScanResult.status,
                ScanResult.macd_buy_triggered_today,
                ScanResult.macd_turning_up,
            )
            .filter(ScanResult.run_id == run.id)
            .all()
        )
        scored = [row for row in rows if row.status == "scored"]

        # 100002: only the first quality entry and re-entries after leaving.
        for row in scored:
            grade = row.grade or ""
            if grade == "quality" and previous_grade.get(row.stock_code) != "quality":
                kind = "首次" if row.stock_code not in previous_grade else "重新进入"
                seeds.append(
                    EventSeed(
                        algorithm=ALGORITHM_100002,
                        signal_type=SIGNAL_QUALITY,
                        stock_code=row.stock_code,
                        stock_name=row.stock_name,
                        trade_date=run.trade_date,
                        event_kind=kind,
                    )
                )
            previous_grade[row.stock_code] = grade

        # 100003: one event per stock/day, with combined signals taking priority.
        for row in scored:
            if row.macd_buy_triggered_today and row.macd_turning_up:
                signal = SIGNAL_BOTH
                double_keys.add((row.stock_code, run.trade_date))
            elif row.macd_buy_triggered_today:
                signal = SIGNAL_BUY
            elif row.macd_turning_up:
                signal = SIGNAL_TURNING
            else:
                continue
            seeds.append(
                EventSeed(
                    algorithm=ALGORITHM_100003,
                    signal_type=signal,
                    stock_code=row.stock_code,
                    stock_name=row.stock_name,
                    trade_date=run.trade_date,
                )
            )

        # 100004: open and add are recommendations; open wins if both exist.
        strategy_run = strategy_by_date.get(run.trade_date)
        if strategy_run is not None:
            signals = (
                db.query(
                    StrategySignal.stock_code,
                    StrategySignal.stock_name,
                    StrategySignal.action,
                )
                .filter(StrategySignal.run_id == strategy_run.id)
                .filter(StrategySignal.action.in_(("open", "add")))
                .all()
            )
            by_stock: dict[str, object] = {}
            for signal in signals:
                current = by_stock.get(signal.stock_code)
                if current is None or signal.action == "open":
                    by_stock[signal.stock_code] = signal
            for signal in by_stock.values():
                if signal.action == "open":
                    open_keys.add((signal.stock_code, run.trade_date))
                seeds.append(
                    EventSeed(
                        algorithm=ALGORITHM_100004,
                        signal_type=SIGNAL_OPEN if signal.action == "open" else SIGNAL_ADD,
                        stock_code=signal.stock_code,
                        stock_name=signal.stock_name,
                        trade_date=run.trade_date,
                    )
                )

    # Composite tag: 100004 open + 100003 double signal on the same stock/day.
    tagged: list[EventSeed] = []
    for seed in seeds:
        composite = (
            seed.algorithm in {ALGORITHM_100003, ALGORITHM_100004}
            and (seed.stock_code, seed.trade_date) in double_keys
            and (seed.stock_code, seed.trade_date) in open_keys
        )
        tagged.append(
            EventSeed(
                algorithm=seed.algorithm,
                signal_type=seed.signal_type,
                stock_code=seed.stock_code,
                stock_name=seed.stock_name,
                trade_date=seed.trade_date,
                event_kind=seed.event_kind,
                composite=composite,
            )
        )
    tagged.sort(
        key=lambda item: (
            item.trade_date,
            item.algorithm,
            item.signal_type,
            item.stock_code,
        )
    )
    return tagged


def sync_price_history(db: Session, start_date: date, end_date: date) -> int:
    """Fetch raw OHLCV + adj factor for every missing trade date.

    Returns the number of trade dates fetched.  The operation is idempotent:
    dates already recorded in ``price_sync_days`` are skipped.
    """
    calendar = _trade_calendar(start_date, end_date)
    if not calendar:
        return 0
    synced = {
        item.trade_date
        for item in db.query(PriceSyncDay)
        .filter(PriceSyncDay.trade_date.in_(calendar))
        .all()
    }
    missing = [item for item in calendar if item not in synced]
    if not missing:
        return 0

    stock_codes = {code for (code,) in db.query(Stock.code).all()}
    fetched = 0
    now = datetime.now()
    for trade_date in missing:
        # Do not cache today's still-forming daily bar before the close.
        if trade_date == date.today() and now.hour < 16:
            continue
        try:
            daily_rows = tushare_client.get_daily_by_trade_date(trade_date)
            adj_rows = tushare_client.get_adj_factor_by_trade_date(trade_date)
        except Exception:
            logger.exception("price history fetch failed for %s", trade_date)
            continue
        adj_by_code = {
            _bare_code(row["ts_code"]): row["adj_factor"] for row in adj_rows
        }
        existing = {
            item.stock_code
            for item in db.query(PriceHistory.stock_code)
            .filter(PriceHistory.trade_date == trade_date)
            .all()
        }
        batch: list[PriceHistory] = []
        for row in daily_rows:
            code = _bare_code(row["ts_code"])
            if code not in stock_codes or code in existing:
                continue
            batch.append(
                PriceHistory(
                    stock_code=code,
                    trade_date=trade_date,
                    open=row["open"],
                    high=row["high"],
                    low=row["low"],
                    close=row["close"],
                    volume=row["volume"],
                    amount=row["amount"],
                    adj_factor=adj_by_code.get(code, 1.0),
                )
            )
        if batch:
            db.bulk_save_objects(batch)
        db.add(PriceSyncDay(trade_date=trade_date))
        db.commit()
        fetched += 1
    return fetched


def _load_adjusted_bars(
    db: Session,
    codes: Iterable[str],
    start_date: date,
    end_date: date,
) -> tuple[dict[str, dict[date, PriceBar]], dict[tuple[str, date], float]]:
    code_set = set(codes)
    if not code_set:
        return {}, {}
    rows = (
        db.query(PriceHistory)
        .filter(
            PriceHistory.stock_code.in_(code_set),
            PriceHistory.trade_date >= start_date,
            PriceHistory.trade_date <= end_date,
        )
        .all()
    )
    bars: dict[str, dict[date, PriceBar]] = {}
    raw_opens: dict[tuple[str, date], float] = {}
    for row in rows:
        factor = row.adj_factor or 1.0
        bars.setdefault(row.stock_code, {})[row.trade_date] = PriceBar(
            trade_date=row.trade_date,
            open=row.open * factor,
            high=row.high * factor,
            low=row.low * factor,
            close=row.close * factor,
            volume=row.volume,
        )
        raw_opens[(row.stock_code, row.trade_date)] = row.open
    return bars, raw_opens


def build_performance(
    db: Session,
    start_date: date,
    end_date: date,
    *,
    algorithm: str | None = None,
    signal_type: str | None = None,
    composite: bool | None = None,
    windows: Sequence[int] = WINDOW_ORDER,
    alpha: float = DEFAULT_ALPHA,
    min_sample: int = 20,
) -> tuple[PerformanceSummary, list[EventPerformance], list[date]]:
    """Build all events, fetch prices, evaluate windows and aggregate groups."""
    seeds = load_event_seeds(db, start_date, end_date)
    if algorithm:
        seeds = [item for item in seeds if item.algorithm == algorithm]
    if signal_type:
        seeds = [item for item in seeds if item.signal_type == signal_type]
    if composite is not None:
        seeds = [item for item in seeds if item.composite is composite]

    today = date.today()
    calendar = _trade_calendar(start_date, today)
    if not calendar:
        return (
            PerformanceSummary(
                groups=(),
                alpha_iid=None,
                alpha_nw=None,
                delta_alpha=None,
                alpha0=alpha,
                min_sample=min_sample,
                events=(),
            ),
            [],
            [],
        )

    # Entry is the first trading day after the recommendation date.  Events
    # whose entry date is not yet available stay un-evaluated.
    next_trading: dict[date, date] = {}
    for index, trade_date in enumerate(calendar[:-1]):
        next_trading[trade_date] = calendar[index + 1]

    events: list[RecommendationEvent] = []
    for seed in seeds:
        entry_date = next_trading.get(seed.trade_date)
        if entry_date is None:
            continue
        events.append(
            RecommendationEvent(
                event_id=seed.event_id,
                algorithm=seed.algorithm,
                signal_type=seed.signal_type,
                stock_code=seed.stock_code,
                stock_name=seed.stock_name,
                trade_date=seed.trade_date,
                entry_date=entry_date,
                entry_price=0.0,
                entry_price_raw=None,
                event_kind=seed.event_kind,
                composite=seed.composite,
            )
        )

    if not events:
        return (
            PerformanceSummary(
                groups=(),
                alpha_iid=None,
                alpha_nw=None,
                delta_alpha=None,
                alpha0=alpha,
                min_sample=min_sample,
                events=(),
            ),
            [],
            calendar,
        )

    # Fetch price history up to today.  Missing future windows become pending
    # in evaluate_event because the calendar ends at today.
    earliest = min(event.entry_date for event in events)
    sync_price_history(db, earliest, today)
    latest_price_date = (
        db.query(PriceHistory.trade_date)
        .order_by(PriceHistory.trade_date.desc())
        .limit(1)
        .scalar()
    )
    evaluation_calendar = (
        [item for item in calendar if item <= latest_price_date]
        if latest_price_date is not None
        else calendar
    )
    evaluation_index = {
        item: index for index, item in enumerate(evaluation_calendar)
    }
    bars_by_code, raw_opens = _load_adjusted_bars(
        db,
        {event.stock_code for event in events},
        earliest,
        latest_price_date or today,
    )

    evaluated: list[EventPerformance] = []
    for event in events:
        # A recommendation whose entry session has not closed yet is not a
        # performance event; it stays on the daily signal page until the next
        # trading day's open is available.
        if latest_price_date is not None and event.entry_date > latest_price_date:
            continue
        stock_bars = bars_by_code.get(event.stock_code, {})
        entry_bar = stock_bars.get(event.entry_date)
        if entry_bar is not None and entry_bar.open > 0:
            event = RecommendationEvent(
                event_id=event.event_id,
                algorithm=event.algorithm,
                signal_type=event.signal_type,
                stock_code=event.stock_code,
                stock_name=event.stock_name,
                trade_date=event.trade_date,
                entry_date=event.entry_date,
                entry_price=entry_bar.open,
                entry_price_raw=raw_opens.get((event.stock_code, event.entry_date)),
                event_kind=event.event_kind,
                composite=event.composite,
            )
        evaluated.append(
            evaluate_event(event, evaluation_calendar, stock_bars, windows=windows)
        )

    entry_index_by_event = {
        item.event.event_id: evaluation_index[item.event.entry_date]
        for item in evaluated
        if item.event.entry_date in evaluation_index
    }
    groups: list[GroupStats] = []
    keys = sorted(
        {(item.event.algorithm, item.event.signal_type) for item in evaluated}
    )
    for group_algorithm, group_signal in keys:
        for window in windows:
            groups.append(
                summarize_group(
                    evaluated,
                    group_algorithm,
                    group_signal,
                    window,
                    entry_index_by_event=entry_index_by_event,
                    min_sample=min_sample,
                    alpha=alpha,
                )
            )
    alpha_iid, alpha_nw, delta = alpha_star(
        groups, alpha=alpha, min_sample=min_sample
    )
    summary = PerformanceSummary(
        groups=tuple(groups),
        alpha_iid=alpha_iid,
        alpha_nw=alpha_nw,
        delta_alpha=delta,
        alpha0=alpha,
        min_sample=min_sample,
        events=tuple(evaluated),
    )
    return summary, evaluated, evaluation_calendar


_CACHE_LOCK = threading.Lock()
_PERF_CACHE: dict[tuple, tuple[float, tuple]] = {}
_CACHE_MAX_ENTRIES = 32


def clear_performance_cache() -> None:
    with _CACHE_LOCK:
        _PERF_CACHE.clear()


def _performance_data_version(db: Session) -> tuple[str, ...]:
    """Cheap fingerprint that changes whenever scan/strategy/price data changes."""
    scan = (
        db.query(
            func.max(ScanRun.id),
            func.max(ScanRun.finished_at),
            func.count(ScanRun.id),
        )
        .filter(ScanRun.status == "done")
        .one()
    )
    strategy = (
        db.query(
            func.max(StrategyRun.id),
            func.max(StrategyRun.finished_at),
            func.count(StrategyRun.id),
        )
        .filter(StrategyRun.status == "done")
        .one()
    )
    price = db.query(
        func.max(PriceSyncDay.trade_date),
        func.count(PriceSyncDay.trade_date),
    ).one()
    return tuple(str(value) for value in (*scan, *strategy, *price))


def _cache_key(
    start_date: date,
    end_date: date,
    algorithm: str | None,
    signal_type: str | None,
    composite: bool | None,
    windows: Sequence[int],
    alpha: float,
    min_sample: int,
    version: tuple[str, ...],
) -> tuple:
    return (
        start_date,
        end_date,
        algorithm,
        signal_type,
        composite,
        tuple(windows),
        alpha,
        min_sample,
        version,
    )


def _copy_result(
    result: tuple[PerformanceSummary, list[EventPerformance], list[date]]
) -> tuple[PerformanceSummary, list[EventPerformance], list[date]]:
    summary, events, calendar = result
    return summary, list(events), list(calendar)


def build_performance_cached(
    db: Session,
    start_date: date,
    end_date: date,
    *,
    algorithm: str | None = None,
    signal_type: str | None = None,
    composite: bool | None = None,
    windows: Sequence[int] = WINDOW_ORDER,
    alpha: float = DEFAULT_ALPHA,
    min_sample: int = 20,
) -> tuple[PerformanceSummary, list[EventPerformance], list[date]]:
    """Return a cached performance summary keyed by query + data version.

    The first request for a query computes the full event set and warms the
    cache; later requests are served from memory until the TTL expires or a new
    scan/strategy/price date is stored.
    """
    ttl = max(0, settings.recommendation_cache_seconds)
    version = _performance_data_version(db)
    key = _cache_key(
        start_date, end_date, algorithm, signal_type, composite,
        windows, alpha, min_sample, version,
    )
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _PERF_CACHE.get(key)
        if entry is not None:
            stored_at, result = entry
            if ttl > 0 and now - stored_at < ttl:
                return _copy_result(result)
            _PERF_CACHE.pop(key, None)

    result = build_performance(
        db,
        start_date,
        end_date,
        algorithm=algorithm,
        signal_type=signal_type,
        composite=composite,
        windows=windows,
        alpha=alpha,
        min_sample=min_sample,
    )
    post_version = _performance_data_version(db)
    post_key = _cache_key(
        start_date, end_date, algorithm, signal_type, composite,
        windows, alpha, min_sample, post_version,
    )
    stored_at = time.monotonic()
    with _CACHE_LOCK:
        for stale_key in [
            item_key
            for item_key, (item_stored_at, _) in _PERF_CACHE.items()
            if ttl <= 0 or stored_at - item_stored_at >= ttl
        ]:
            _PERF_CACHE.pop(stale_key, None)
        _PERF_CACHE[key] = (stored_at, result)
        _PERF_CACHE[post_key] = (stored_at, result)
        while len(_PERF_CACHE) > _CACHE_MAX_ENTRIES:
            oldest = next(iter(_PERF_CACHE))
            _PERF_CACHE.pop(oldest, None)
    return _copy_result(result)
