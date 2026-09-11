"""Read and run the independent 100004-v1 simulated strategy."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import schemas
from app.deps import get_db, require_scan_token
from app.models import StrategySignal
from app.services import trend_strategy

router = APIRouter(prefix="/strategy/100004", tags=["strategy-100004"])
DISPLAY_SIGNAL_LIMIT = 20


@router.post("/run", response_model=schemas.StrategyRunOut, dependencies=[Depends(require_scan_token)])
def run_strategy(db: Session = Depends(get_db)) -> schemas.StrategyRunOut:
    """Run the latest-date full market scan synchronously for this strategy only."""
    run = trend_strategy.run_latest_market(db)
    if run.status == "failed":
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=run.error or "策略扫描失败")
    return schemas.StrategyRunOut.model_validate(run)


@router.get("/latest", response_model=schemas.StrategyLatestOut)
def latest_strategy(
    trade_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> schemas.StrategyLatestOut:
    run = trend_strategy.completed_run_for_date(db, trade_date)
    if run is None:
        return schemas.StrategyLatestOut()
    sell_rows = [
        row
        for action in ("reduce", "close")
        for row in trend_strategy.latest_signals(db, run.id, action)
    ][:DISPLAY_SIGNAL_LIMIT]
    return schemas.StrategyLatestOut(
        run=schemas.StrategyRunOut.model_validate(run),
        open_signals=[
            _signal_out(row)
            for row in trend_strategy.latest_signals(
                db, run.id, "open", limit=DISPLAY_SIGNAL_LIMIT
            )
        ],
        add_signals=[_signal_out(row) for row in trend_strategy.latest_signals(db, run.id, "add")],
        sell_signals=[_signal_out(row) for row in sell_rows],
    )


@router.get("/stocks/{code}", response_model=schemas.StrategyStockOut)
def stock_strategy(code: str, db: Session = Depends(get_db)) -> schemas.StrategyStockOut:
    if not (code.isdigit() and len(code) == 6):
        raise HTTPException(status_code=400, detail="股票代码必须是6位数字")
    latest = trend_strategy.latest_signal_for_stock(db, code)
    if latest is None:
        raise HTTPException(status_code=404, detail="该股票暂无100004-v1策略扫描结果")
    history = trend_strategy.signal_history(db, code)
    return schemas.StrategyStockOut(
        latest=_signal_out(latest), history=[_signal_out(row) for row in history]
    )


def _signal_out(row: StrategySignal) -> schemas.StrategySignalOut:
    return schemas.StrategySignalOut(
        code=row.stock_code,
        name=row.stock_name,
        market=row.market,
        trade_date=row.trade_date,
        algorithm_version=row.algorithm_version,
        action=row.action,
        position_delta=row.position_delta,
        position_after=row.position_after,
        average_cost_after=row.average_cost_after,
        entry_level=row.entry_level,
        sell_rule=row.sell_rule,
        environment_allowed=row.environment_allowed,
        details=row.details or {},
    )
