#!/usr/bin/env python3
"""Backfill factor snapshots for the most recent one-month window."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings
from app.database import SessionLocal
from app.models import Stock
from app.services import factor, scanner


def main() -> int:
    end = date.today()
    start = end - timedelta(days=31)
    started = time.time()
    counts: Counter[str] = Counter()

    with SessionLocal() as db:
        all_trade_dates = scanner._scan_trade_dates()  # noqa: SLF001
        trade_dates = [item for item in all_trade_dates if start <= item <= end]
        if not trade_dates:
            print("最近1个月没有可回填的交易日")
            return 0

        print(
            f"开始回填最近1个月快照：{trade_dates[0].isoformat()} ~ {trade_dates[-1].isoformat()}"
        )
        for current_trade_date in trade_dates:
            current_dates = [
                item for item in all_trade_dates if item <= current_trade_date
            ]
            bundles = scanner._build_scan_inputs(current_dates)  # noqa: SLF001
            scanner._upsert_scan_stocks(db, [bundle.stock for bundle in bundles])  # noqa: SLF001
            db.flush()
            day_counts: Counter[str] = Counter()
            for bundle in bundles:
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
                    stock = db.get(Stock, bundle.stock["code"])
                    if stock is not None:
                        factor.persist_snapshot(db, stock, scored.factor_result)
            db.commit()
            counts.update(day_counts)
            print(
                f"{current_trade_date.isoformat()} 回填完成："
                f"成功 {day_counts['scored']}，排除 {day_counts['excluded']}，失败 {day_counts['failed']}"
            )

    elapsed = time.time() - started
    print(
        "回填完成："
        f"成功 {counts['scored']}，排除 {counts['excluded']}，失败 {counts['failed']}，"
        f"耗时 {elapsed:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
