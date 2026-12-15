#!/usr/bin/env python3
"""Rebuild the latest 100004 strategy state after a historical backfill.

Backfilling earlier trade dates advances/sets ``strategy_states`` to the last
backfilled date.  This script clears those states, removes the latest strategy
run, and replays the latest market so future scans continue from the correct
state and the latest signal set is regenerated.

Usage (from backend/):
    python scripts/restore_latest_strategy_state.py
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import time

from sqlalchemy import desc

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import SessionLocal
from app.models import StrategyRun, StrategySignal, StrategyState
from app.services import trend_strategy


def main() -> int:
    started = time.time()
    with SessionLocal() as db:
        latest = (
            db.query(StrategyRun)
            .order_by(desc(StrategyRun.trade_date), desc(StrategyRun.id))
            .first()
        )
        if latest is not None:
            print(
                f"清理最新策略运行 {latest.id}（{latest.trade_date}）和全部策略状态",
                flush=True,
            )
            db.query(StrategySignal).filter(
                StrategySignal.run_id == latest.id
            ).delete()
            db.delete(latest)
        else:
            print("没有已有策略运行，将直接重建", flush=True)
        db.query(StrategyState).delete()
        db.commit()

        print("开始回放最新交易日的 100004 状态……", flush=True)
        run = trend_strategy.run_latest_market(db)
        print(
            f"完成：run={run.id} 交易日={run.trade_date} 状态={run.status} "
            f"开仓={run.open_count} 加仓={run.add_count} 卖出={run.reduce_count + run.close_count} "
            f"耗时={time.time()-started:.1f}s",
            flush=True,
        )
        if run.status != "done":
            print(f"失败原因：{run.error}", flush=True)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
