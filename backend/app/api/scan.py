"""Market scan endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app import schemas
from app.config import settings
from app.deps import get_db, require_scan_token
from app.models import ScanResult, ScanRun
from app.services import scanner

router = APIRouter(prefix="/scan", tags=["scan"])


@router.post(
    "/run",
    response_model=schemas.ScanTriggerOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_scan_token)],
)
def run_scan(db: Session = Depends(get_db)) -> schemas.ScanTriggerOut:
    run = scanner.run_daily_scan(db)
    message = (
        f"扫描完成：共 {run.total} 只，成功 {run.success_count} 只"
        if run.status == "done"
        else f"扫描状态：{run.status}"
    )
    if run.status == "failed":
        message = f"扫描失败：{run.error or '未知错误'}"
    return schemas.ScanTriggerOut(
        run_id=run.id,
        status=run.status,
        trade_date=run.trade_date,
        algorithm_version=run.algorithm_version,
        message=message,
    )


@router.get("/latest", response_model=schemas.ScanLatestOut)
def latest_scan(
    limit: int = Query(default=settings.scan_top_limit, ge=1, le=100),
    db: Session = Depends(get_db),
) -> schemas.ScanLatestOut:
    run = scanner.latest_completed_run(db)
    if run is None:
        return schemas.ScanLatestOut(run=None, results=[])
    rows = scanner.top_results(db, run.id, limit)
    return schemas.ScanLatestOut(
        run=schemas.ScanRunOut.model_validate(run),
        results=[_result_out(row) for row in rows],
    )


@router.get("/runs", response_model=list[schemas.ScanRunOut])
def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[schemas.ScanRunOut]:
    return [
        schemas.ScanRunOut.model_validate(row)
        for row in scanner.recent_runs(db, limit)
    ]


def _result_out(row: ScanResult) -> schemas.ScanResultOut:
    return schemas.ScanResultOut(
        code=row.stock_code,
        name=row.stock_name,
        market=row.market,
        score=float(row.score or 0),
        grade=row.grade or "weak",
        trend_score=float(row.trend_score or 0),
        momentum_score=float(row.momentum_score or 0),
        slope=float(row.slope or 0),
        trade_date=row.trade_date,
        algorithm_version=row.algorithm_version,
    )
