#!/usr/bin/env python3
"""Backfill factor snapshots for the most recent one-month window."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import sys
import time

from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings
from app.database import SessionLocal
from app.models import FactorSnapshot, Stock
from app.services import factor, scanner

PROGRESS_EVERY = 100


def main() -> int:
    end = date.today()
    start = end - timedelta(days=31)
    started = time.time()
    counts: Counter[str] = Counter()

    with SessionLocal() as db:
        all_trade_dates = scanner._scan_trade_dates()  # noqa: SLF001
        trade_dates = [item for item in all_trade_dates if start <= item <= end]
        if not trade_dates:
            print("最近1个月没有可回填的交易日", flush=True)
            return 0

        print(
            f"开始回填最近1个月快照：{trade_dates[0].isoformat()} ~ {trade_dates[-1].isoformat()}",
            flush=True,
        )
        total_days = len(trade_dates)
        for index, current_trade_date in enumerate(trade_dates, start=1):
            day_started = time.time()
            current_dates = [
                item for item in all_trade_dates if item <= current_trade_date
            ]
            print(
                f"[{index}/{total_days}] 开始处理 {current_trade_date.isoformat()}："
                f"使用截至当日的 {len(current_dates)} 个交易日构建输入",
                flush=True,
            )
            bundles = scanner._build_scan_inputs(current_dates)  # noqa: SLF001
            print(
                f"[{index}/{total_days}] {current_trade_date.isoformat()} 输入构建完成："
                f"{len(bundles)} 只股票，开始打分与落库",
                flush=True,
            )
            stock_map = _prepare_stock_map(db, [bundle.stock for bundle in bundles])
            snapshot_map = _snapshot_map_for_bundles(
                db,
                bundles,
                settings.algorithm_version,
                stock_map.keys(),
            )
            db.flush()
            day_counts: Counter[str] = Counter()
            total_stocks = len(bundles)
            for stock_index, bundle in enumerate(bundles, start=1):
                run_stub = type(
                    "RunStub",
                    (),
                    {
                        "id": 0,
                        "trade_date": current_trade_date,
                        "algorithm_version": settings.algorithm_version,
                    },
                )()
                scored = scanner._score_bundle(run_stub, bundle)  # noqa: SLF001
                day_counts[scored.scan_result.status] += 1
                if (
                    scored.scan_result.status == "scored"
                    and scored.factor_result is not None
                ):
                    stock = stock_map.get(bundle.stock["code"])
                    if stock is not None:
                        _persist_snapshot_cached(
                            db,
                            stock,
                            scored.factor_result,
                            snapshot_map,
                        )
                if (
                    stock_index % PROGRESS_EVERY == 0
                    or stock_index == total_stocks
                ):
                    print(
                        f"[{index}/{total_days}] {current_trade_date.isoformat()} 打分进度："
                        f"{stock_index}/{total_stocks}，"
                        f"成功 {day_counts['scored']}，"
                        f"排除 {day_counts['excluded']}，"
                        f"失败 {day_counts['failed']}",
                        flush=True,
                    )
            db.commit()
            counts.update(day_counts)
            print(
                f"{current_trade_date.isoformat()} 回填完成："
                f"成功 {day_counts['scored']}，排除 {day_counts['excluded']}，失败 {day_counts['failed']}，"
                f"耗时 {time.time() - day_started:.1f}s",
                flush=True,
            )

    elapsed = time.time() - started
    print(
        "回填完成："
        f"成功 {counts['scored']}，排除 {counts['excluded']}，失败 {counts['failed']}，"
        f"耗时 {elapsed:.1f}s",
        flush=True,
    )
    return 0


def _prepare_stock_map(db: Session, stocks: list[dict]) -> dict[str, Stock]:
    codes = [item["code"] for item in stocks]
    existing = (
        db.query(Stock)
        .filter(Stock.code.in_(codes))
        .all()
    )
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
        stock.listing_date = scanner._parse_list_date(item.get("list_date"))  # noqa: SLF001
        stock.is_st = "ST" in stock.name.upper()
        stock.metadata_source = "tushare_stock_basic"
    return stock_map


def _snapshot_map_for_day(
    db: Session,
    trade_dates: set[date],
    algorithm_version: str,
    stock_codes,
) -> dict[tuple[str, date, str], FactorSnapshot]:
    if not trade_dates:
        return {}
    rows = (
        db.query(FactorSnapshot)
        .filter(
            FactorSnapshot.trade_date.in_(list(trade_dates)),
            FactorSnapshot.algorithm_version == algorithm_version,
            FactorSnapshot.stock_code.in_(list(stock_codes)),
        )
        .all()
    )
    return {
        (row.stock_code, row.trade_date, row.algorithm_version): row
        for row in rows
    }


def _snapshot_map_for_bundles(
    db: Session,
    bundles,
    algorithm_version: str,
    stock_codes,
) -> dict[tuple[str, date, str], FactorSnapshot]:
    trade_dates = {
        bundle.rows[-1].trade_date
        for bundle in bundles
        if bundle.rows
    }
    return _snapshot_map_for_day(db, trade_dates, algorithm_version, stock_codes)


def _persist_snapshot_cached(
    db: Session,
    stock: Stock,
    result: factor.FactorResult,
    snapshot_map: dict[tuple[str, date, str], FactorSnapshot],
) -> FactorSnapshot:
    key = (stock.code, result.trade_date, result.algorithm_version)
    snapshot = snapshot_map.get(key)
    if snapshot is None:
        snapshot = FactorSnapshot(
            stock_code=stock.code,
            trade_date=result.trade_date,
            algorithm_version=result.algorithm_version,
        )
        db.add(snapshot)
        snapshot_map[key] = snapshot
    snapshot.score = result.score
    snapshot.grade = result.grade
    snapshot.trend_score = result.trend_score
    snapshot.momentum_score = result.momentum_score
    snapshot.slope = result.slope
    snapshot.details = result.factors
    snapshot.market_source = factor.DEFAULT_SNAPSHOT_SOURCES.market
    snapshot.money_flow_source = factor.DEFAULT_SNAPSHOT_SOURCES.money_flow
    return snapshot


if __name__ == "__main__":
    raise SystemExit(main())
