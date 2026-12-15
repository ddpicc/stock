#!/usr/bin/env python3
"""Backfill historical market scans for a date range.

Unlike running ``execute_scan`` once per date, this script fetches the
full-market daily/adj/moneyflow data once and reuses it for every target
date.  It is intended for local development and acceptance data; it does not
change the production scan path.

Usage (from backend/):
    python scripts/backfill_scan_history.py --start 2026-12-04 --end 2026-12-11
"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import SessionLocal
from app.services import scanner


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, help="开始日期 YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="结束日期 YYYY-MM-DD")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    if start > end:
        print("开始日期不能晚于结束日期", flush=True)
        return 2

    all_dates = scanner._scan_trade_dates(end_date=end)  # noqa: SLF001
    target_dates = [item for item in all_dates if start <= item <= end]
    if not target_dates:
        print("区间内没有交易日", flush=True)
        return 0

    print(
        f"准备回填 {target_dates[0]} ~ {target_dates[-1]}，"
        f"共 {len(target_dates)} 个交易日；输入行情覆盖 {all_dates[0]} ~ {all_dates[-1]}",
        flush=True,
    )
    started = time.time()

    print("开始一次性拉取全市场行情/复权/资金流……", flush=True)
    full_bundles = scanner._build_scan_inputs(all_dates)  # noqa: SLF001
    print(f"行情输入构建完成：{len(full_bundles)} 只股票，耗时 {time.time()-started:.1f}s", flush=True)

    with SessionLocal() as db:
        for index, target_date in enumerate(target_dates, start=1):
            day_started = time.time()
            run, trade_dates, should_execute = scanner.start_scan(
                db,
                target_date,
                queued=False,
                idempotent_done=True,
            )
            if not should_execute:
                print(f"[{index}/{len(target_dates)}] {target_date} 已有完成扫描，跳过", flush=True)
                continue

            # Filter the already-fetched full-market bundles so each target
            # date only sees data available up to that date.
            bundles = [
                scanner.ScanInputBundle(
                    stock=bundle.stock,
                    rows=tuple(
                        row for row in bundle.rows if row.trade_date <= target_date
                    ),
                )
                for bundle in full_bundles
            ]
            result = scanner.execute_scan(
                db,
                run.id,
                trade_dates=[item for item in all_dates if item <= target_date],
                bundles=bundles,
            )
            print(
                f"[{index}/{len(target_dates)}] {target_date} 完成："
                f"状态={result.status} 总数={result.total} 成功={result.success_count} "
                f"优质={result.quality_count} 观望={result.watch_count} "
                f"MACD买入={result.macd_buy_triggered_count} "
                f"双重={result.macd_both_signal_count} "
                f"耗时={time.time()-day_started:.1f}s",
                flush=True,
            )
            if result.status != "done":
                print(f"  失败原因：{result.error}", flush=True)

    print(f"全部完成，总耗时 {time.time()-started:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
