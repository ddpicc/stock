#!/usr/bin/env python3
"""Backfill raw OHLCV + adjustment factors for recommendation returns.

Usage (from backend/):
    python scripts/backfill_price_history.py --start 2026-06-15 --end 2026-12-11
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
from app.services import recommendation


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    started = time.time()
    with SessionLocal() as db:
        fetched = recommendation.sync_price_history(db, start, end)
    print(
        f"价格历史回填完成：{start} ~ {end}，本次拉取 {fetched} 个交易日，"
        f"耗时 {time.time()-started:.1f}s",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
