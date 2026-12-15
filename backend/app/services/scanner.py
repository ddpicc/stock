"""Full-market scan orchestration using Tushare batch data."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import and_, desc
from sqlalchemy.orm import Session

from app.algorithm.trend_trading_100004 import ALGORITHM_VERSION as TREND_STRATEGY_ALGORITHM_VERSION
from app.algorithm.engine import DailyInput, ScoringInput
from app.algorithm.turning_points import detect_daily_turning_points
from app.config import settings
from app.models import ScanResult, ScanRun, Stock, StrategyRun, StrategySignal
from app.services import factor, market_data, tushare_client
from app.services.errors import (
    DataIncompleteError,
    DataSourceError,
    ScanAlreadyRunningError,
)

logger = logging.getLogger(__name__)
QUERY_CHUNK_SIZE = 500
PROGRESS_COMMIT_EVERY = 100

SCAN_SOURCES = {
    "market": tushare_client.MARKET_SOURCE,
    "money_flow": tushare_client.SOURCE,
}


@dataclass
class ScanInputBundle:
    stock: dict[str, Any]
    rows: tuple[DailyInput, ...]


@dataclass(frozen=True)
class ScoredBundle:
    scan_result: ScanResult
    factor_result: factor.FactorResult | None = None


def latest_completed_run(db: Session) -> ScanRun | None:
    return completed_run_for_date(db)


def completed_run_for_date(
    db: Session,
    trade_date: date | None = None,
) -> ScanRun | None:
    query = db.query(ScanRun).filter(ScanRun.status == "done")
    if trade_date is not None:
        query = query.filter(ScanRun.trade_date == trade_date)
    return query.order_by(desc(ScanRun.trade_date), desc(ScanRun.finished_at)).first()


def latest_completed_run_on_or_before(db: Session, trade_date: date) -> ScanRun | None:
    return (
        db.query(ScanRun)
        .filter(
            ScanRun.status == "done",
            ScanRun.trade_date <= trade_date,
        )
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


def macd_buy_results(db: Session, run_id: int, limit: int) -> list[ScanResult]:
    return (
        db.query(ScanResult)
        .filter(
            ScanResult.run_id == run_id,
            ScanResult.status == "scored",
            ScanResult.macd_buy_triggered_today.is_(True),
        )
        .order_by(desc(ScanResult.score), ScanResult.stock_code.asc())
        .limit(limit)
        .all()
    )


def macd_buy_active_results(db: Session, run_id: int, limit: int) -> list[ScanResult]:
    return (
        db.query(ScanResult)
        .filter(
            ScanResult.run_id == run_id,
            ScanResult.status == "scored",
            ScanResult.macd_buy_active.is_(True),
        )
        .order_by(desc(ScanResult.score), ScanResult.stock_code.asc())
        .limit(limit)
        .all()
    )


def macd_turning_up_results(db: Session, run_id: int, limit: int) -> list[ScanResult]:
    return (
        db.query(ScanResult)
        .filter(
            ScanResult.run_id == run_id,
            ScanResult.status == "scored",
            ScanResult.macd_turning_up.is_(True),
        )
        .order_by(desc(ScanResult.score), ScanResult.stock_code.asc())
        .limit(limit)
        .all()
    )


def macd_both_signal_results(db: Session, run_id: int, limit: int) -> list[ScanResult]:
    """当天同时满足买入触发与上行拐点的股票（按评分降序）。"""
    return (
        db.query(ScanResult)
        .filter(
            ScanResult.run_id == run_id,
            ScanResult.status == "scored",
            ScanResult.macd_buy_triggered_today.is_(True),
            ScanResult.macd_turning_up.is_(True),
        )
        .order_by(desc(ScanResult.score), ScanResult.stock_code.asc())
        .limit(limit)
        .all()
    )


def macd_both_open_results(db: Session, run_id: int, limit: int) -> list[ScanResult]:
    """Return the true same-day intersection with 100004 first/re-entry opens."""
    scan_run = db.get(ScanRun, run_id)
    if scan_run is None:
        return []
    return (
        db.query(ScanResult)
        .join(
            StrategySignal,
            and_(
                StrategySignal.stock_code == ScanResult.stock_code,
                StrategySignal.trade_date == scan_run.trade_date,
                StrategySignal.algorithm_version == TREND_STRATEGY_ALGORITHM_VERSION,
                StrategySignal.action == "open",
            ),
        )
        .join(StrategyRun, StrategyRun.id == StrategySignal.run_id)
        .filter(
            ScanResult.run_id == run_id,
            ScanResult.status == "scored",
            ScanResult.macd_buy_triggered_today.is_(True),
            ScanResult.macd_turning_up.is_(True),
            StrategyRun.trade_date == scan_run.trade_date,
            StrategyRun.algorithm_version == TREND_STRATEGY_ALGORITHM_VERSION,
            StrategyRun.status == "done",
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


def recent_trade_dates(
    limit: int = 120,
    end_date: date | None = None,
) -> list[date]:
    target_end = end_date or date.today()
    window_days = max(settings.scan_history_days, limit * 2)
    dates: list[date] = []
    while len(dates) < limit and window_days <= 3650:
        start = target_end - timedelta(days=window_days)
        dates = tushare_client.get_trade_dates(start, target_end)
        window_days *= 2
    return list(reversed(dates[-limit:]))


def is_trade_date(target: date) -> bool:
    return target in _scan_trade_dates(target)


def get_run(db: Session, run_id: int) -> ScanRun | None:
    return db.get(ScanRun, run_id)


def cancel_run(
    db: Session,
    run_id: int,
    reason: str | None = None,
) -> ScanRun:
    run = get_run(db, run_id)
    if run is None:
        raise ValueError(f"扫描任务不存在: {run_id}")
    if run.status not in {"queued", "running"}:
        raise RuntimeError(f"扫描任务当前状态为 {run.status}，不可取消")
    run.status = "failed"
    run.zero_effective = False
    run.error = (reason or "任务已手动取消")[:2000]
    run.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return run


def run_daily_scan(db: Session, idempotent_done: bool = False) -> ScanRun:
    """Run or return the idempotent scan for the latest trading day."""
    return run_scan(db, idempotent_done=idempotent_done)


def run_scan(
    db: Session,
    trade_date: date | None = None,
    idempotent_done: bool = False,
) -> ScanRun:
    run, trade_dates, should_execute = start_scan(db, trade_date, idempotent_done=idempotent_done)
    if not should_execute:
        return run
    return execute_scan(db, run.id, trade_dates=trade_dates)


def enqueue_scan(
    db: Session,
    trade_date: date | None = None,
    idempotent_done: bool = False,
) -> ScanRun:
    """入队一次扫描，返回对应的 ScanRun。

    - 默认 (idempotent_done=False) 用于手工触发：若当日已有 done 的 run 会重置重跑，
      queued/running 则抛 ScanAlreadyRunningError。
    - idempotent_done=True 用于 cron 等幂等场景：当日已有 done 的 run 时直接返回它，不重跑。
    """
    run, _, _ = start_scan(db, trade_date, queued=True, idempotent_done=idempotent_done)
    return run


def start_scan(
    db: Session,
    trade_date: date | None = None,
    queued: bool = False,
    idempotent_done: bool = False,
) -> tuple[ScanRun, list[date], bool]:
    trade_dates = (
        _scan_trade_dates()
        if trade_date is None
        else _scan_trade_dates(trade_date)
    )
    target_trade_date = trade_date or trade_dates[-1]
    if target_trade_date not in trade_dates:
        raise ValueError(
            f"{target_trade_date.isoformat()} 不是可扫描交易日，"
            "请改选交易日内的 A 股开市日期"
        )
    existing = (
        db.query(ScanRun)
        .filter(
            ScanRun.trade_date == target_trade_date,
            ScanRun.algorithm_version == settings.algorithm_version,
        )
        .one_or_none()
    )
    if existing and existing.status in {"queued", "running"}:
        # 正在排队或运行中，拒绝并发重复触发
        raise ScanAlreadyRunningError(existing)
    if existing and existing.status == "done" and idempotent_done:
        # cron 幂等路径：已完成则直接复用，不重跑
        return existing, trade_dates, False

    run = existing or ScanRun(
        trade_date=target_trade_date,
        algorithm_version=settings.algorithm_version,
        data_sources=SCAN_SOURCES,
    )
    run.status = "queued" if queued else "running"
    run.error = None
    run.zero_effective = False
    run.started_at = datetime.now(timezone.utc)
    run.finished_at = None
    run.data_sources = SCAN_SOURCES
    run.total = 0
    run.quality_count = 0
    run.watch_count = 0
    run.weak_count = 0
    run.success_count = 0
    run.excluded_count = 0
    run.failed_count = 0
    run.macd_buy_triggered_count = 0
    run.macd_buy_active_count = 0
    if existing is None:
        db.add(run)
    else:
        db.query(ScanResult).filter(ScanResult.run_id == run.id).delete()
    db.commit()
    db.refresh(run)
    return run, trade_dates, True


def execute_scan(
    db: Session,
    run_id: int,
    trade_dates: list[date] | None = None,
    bundles: list[ScanInputBundle] | None = None,
) -> ScanRun:
    run = get_run(db, run_id)
    if run is None:
        raise ValueError(f"扫描任务不存在: {run_id}")
    if run.status == "done":
        return run
    if run.status not in {"queued", "running"}:
        return run
    target_trade_date = run.trade_date
    trade_dates = trade_dates or _scan_trade_dates(target_trade_date)
    # Bulk Tushare fetches can take long enough for the DB side to drop an idle
    # checked-out connection. End the current transaction before remote I/O and
    # reacquire a fresh connection when we are ready to persist progress again.
    db.rollback()
    try:
        if run.status != "running":
            run.status = "running"
            run.error = None
            run.started_at = datetime.now(timezone.utc)
            run.finished_at = None
            db.commit()
            db.refresh(run)
            db.rollback()
        if bundles is None:
            bundles = _build_scan_inputs(trade_dates)
        if db.bind is not None and db.bind.dialect.name != "sqlite":
            db.invalidate()
        run = get_run(db, run_id)
        if run is None:
            raise ValueError(f"扫描任务不存在: {run_id}")
        if run.status != "running":
            return run
        run.total = len(bundles)
        run.quality_count = 0
        run.watch_count = 0
        run.weak_count = 0
        run.success_count = 0
        run.excluded_count = 0
        run.failed_count = 0
        run.macd_buy_triggered_count = 0
        run.macd_buy_active_count = 0
        run.macd_turning_up_count = 0
        run.macd_both_signal_count = 0
        run.zero_effective = False
        db.commit()
        db.refresh(run)
        stock_map = _prepare_stock_map(db, [bundle.stock for bundle in bundles])
        snapshot_map = _snapshot_map_for_bundles(
            db,
            bundles,
            settings.algorithm_version,
            stock_map.keys(),
        )
        db.flush()
        for index, bundle in enumerate(bundles, start=1):
            scored = _score_bundle(run, bundle)
            db.add(scored.scan_result)
            if scored.scan_result.status == "scored" and scored.factor_result is not None:
                stock = stock_map.get(bundle.stock["code"])
                if stock is not None:
                    key = (
                        stock.code,
                        scored.factor_result.trade_date,
                        scored.factor_result.algorithm_version,
                    )
                    existing = snapshot_map.get(key)
                    snapshot = factor.persist_snapshot(
                        db,
                        stock,
                        scored.factor_result,
                        existing=existing,
                    )
                    snapshot_map[key] = snapshot
            if scored.scan_result.status == "scored":
                run.success_count += 1
                if scored.scan_result.grade == "quality":
                    run.quality_count += 1
                elif scored.scan_result.grade == "watch":
                    run.watch_count += 1
                else:
                    run.weak_count += 1
                if scored.scan_result.macd_buy_triggered_today:
                    run.macd_buy_triggered_count += 1
                if scored.scan_result.macd_buy_active:
                    run.macd_buy_active_count += 1
                if scored.scan_result.macd_turning_up:
                    run.macd_turning_up_count += 1
                if (
                    scored.scan_result.macd_buy_triggered_today
                    and scored.scan_result.macd_turning_up
                ):
                    run.macd_both_signal_count += 1
            elif scored.scan_result.status == "excluded":
                run.excluded_count += 1
            elif scored.scan_result.status == "failed":
                run.failed_count += 1

            if index % PROGRESS_COMMIT_EVERY == 0 or index == run.total:
                db.commit()
                db.refresh(run)

        # 100004-v1 consumes the same assembled OHLCV bundles, so a user
        # initiated market scan produces both algorithm results without a
        # second full-market Tushare pull.
        from app.services import trend_strategy

        strategy_run = trend_strategy.run_for_bundles(
            db, run.trade_date, bundles, stock_map
        )
        if strategy_run.status != "done":
            logger.error(
                "100004 strategy scan failed alongside market scan: run=%s error=%s",
                strategy_run.id,
                strategy_run.error,
            )

        run.status = "done"
        # 跑完但无任何有效评分（success_count==0，典型是当日行情/资金流尚未对齐）
        # 标记为 zero_effective，状态仍为 done，但前端查看时应提示而非展示空结果
        run.zero_effective = run.success_count == 0
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("market scan failed: run=%s", run_id)
        run = get_run(db, run_id)
        if run is None:
            raise
        run.status = "failed"
        run.zero_effective = False
        run.error = str(exc)[:2000]
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run


def unfinished_runs(db: Session) -> list[ScanRun]:
    return (
        db.query(ScanRun)
        .filter(ScanRun.status.in_(("queued", "running")))
        .order_by(ScanRun.started_at.asc(), ScanRun.id.asc())
        .all()
    )


def _scan_trade_dates(end_date: date | None = None) -> list[date]:
    end = end_date or date.today()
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
        # One intermittently unavailable historical endpoint must not discard
        # the entire market run.  Missing dates are handled per stock below
        # through the existing aligned-row / minimum-history checks.
        try:
            daily_rows = tushare_client.get_daily_by_trade_date(trade_date)
        except DataSourceError as exc:
            logger.warning("skip daily bars for %s: %s", trade_date, exc)
            daily_rows = []
        for row in daily_rows:
            if row["ts_code"] in stock_by_ts_code:
                daily_by_stock[row["ts_code"]][trade_date] = row
        try:
            adj_rows = tushare_client.get_adj_factor_by_trade_date(trade_date)
        except DataSourceError as exc:
            logger.warning("skip adjustment factors for %s: %s", trade_date, exc)
            adj_rows = []
        for row in adj_rows:
            if row["ts_code"] in stock_by_ts_code:
                adj_by_stock[row["ts_code"]][trade_date] = row["adj_factor"]
        try:
            flow_rows = tushare_client.get_money_flow_by_trade_date(trade_date)
        except DataSourceError as exc:
            logger.warning("skip money flow for %s: %s", trade_date, exc)
            flow_rows = []
        for row in flow_rows:
            if row["ts_code"] in stock_by_ts_code:
                flow_by_stock[row["ts_code"]][trade_date] = row["net_amount"]

    bundles: list[ScanInputBundle] = []
    for ts_code, stock in stock_by_ts_code.items():
        latest_adj = market_data.latest_adj_factor(adj_by_stock[ts_code], trade_dates)
        rows = market_data.aligned_rows(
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


def _score_bundle(run: ScanRun, bundle: ScanInputBundle) -> ScoredBundle:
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
            return ScoredBundle(
                scan_result=ScanResult(
                    **base,
                    status="excluded",
                    exclusion_reason="名称含ST或退，按扫描规则剔除",
                )
            )
        if len(bundle.rows) < 79:
            raise DataIncompleteError(
                f"行情与资金流对齐后仅 {len(bundle.rows)} 个交易日，至少需要79日"
            )
        latest_trade_date = bundle.rows[-1].trade_date
        if latest_trade_date != run.trade_date:
            raise DataIncompleteError(
                "目标交易日的行情或资金流尚未完全对齐，"
                f"最新可评分日期为 {latest_trade_date.isoformat()}"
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
        macd_summary = None
        macd_turning_up = False
        if status == "scored":
            turning_result = detect_daily_turning_points(bundle.rows)
            macd_summary = turning_result.open_position_summary
            # 扫描交易日当天是否为 DIF 上行拐点（对应 K 线图红色 ↑ 标志）。
            latest_date = bundle.rows[-1].trade_date
            macd_turning_up = any(
                tp.trade_date == latest_date and tp.direction == "up"
                for tp in turning_result.turning_points
            )
        return ScoredBundle(
            scan_result=ScanResult(
                **base,
                status=status,
                score=result.score,
                grade=result.grade,
                trend_score=result.trend_score,
                momentum_score=result.momentum_score,
                slope=result.slope,
                macd_buy_triggered_today=(
                    bool(macd_summary.triggered_today) if macd_summary else False
                ),
                macd_buy_active=bool(macd_summary.active) if macd_summary else False,
                macd_turning_up=macd_turning_up,
                macd_buy_recent_trigger_date=(
                    macd_summary.recent_trigger_date if macd_summary else None
                ),
                exclusion_reason=result.exclusion_reason,
                factors=result.factors,
            ),
            factor_result=result if status == "scored" else None,
        )
    except DataIncompleteError as exc:
        return ScoredBundle(
            scan_result=ScanResult(**base, status="excluded", exclusion_reason=str(exc))
        )
    except ValueError as exc:
        return ScoredBundle(
            scan_result=ScanResult(**base, status="excluded", exclusion_reason=str(exc))
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("scan stock failed: %s", code)
        return ScoredBundle(
            scan_result=ScanResult(
                **base, status="failed", exclusion_reason=str(exc)[:1000]
            )
        )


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


def _prepare_stock_map(
    db: Session,
    stocks: list[dict[str, Any]],
) -> dict[str, Stock]:
    codes = [item["code"] for item in stocks]
    existing: list[Stock] = []
    for chunk in _chunked(codes, QUERY_CHUNK_SIZE):
        existing.extend(db.query(Stock).filter(Stock.code.in_(chunk)).all())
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
        stock.listing_date = _parse_list_date(item.get("list_date"))
        stock.is_st = "ST" in stock.name.upper()
        stock.metadata_source = "tushare_stock_basic"
    return stock_map


def _snapshot_map_for_bundles(
    db: Session,
    bundles: list[ScanInputBundle],
    algorithm_version: str,
    stock_codes,
) -> dict[tuple[str, date, str], factor.FactorSnapshot]:
    trade_dates = {
        bundle.rows[-1].trade_date
        for bundle in bundles
        if bundle.rows
    }
    if not trade_dates:
        return {}
    rows: list[factor.FactorSnapshot] = []
    trade_date_list = list(trade_dates)
    stock_code_list = list(stock_codes)
    for chunk in _chunked(stock_code_list, QUERY_CHUNK_SIZE):
        rows.extend(
            db.query(factor.FactorSnapshot)
            .filter(
                factor.FactorSnapshot.trade_date.in_(trade_date_list),
                factor.FactorSnapshot.algorithm_version == algorithm_version,
                factor.FactorSnapshot.stock_code.in_(chunk),
            )
            .all()
        )
    return {
        (row.stock_code, row.trade_date, row.algorithm_version): row
        for row in rows
    }


def _chunked(values: list[str], size: int) -> list[list[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]
