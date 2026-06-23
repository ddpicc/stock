"""Scan endpoints: trigger daily scan and read run history."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session, selectinload

from app import schemas
from app.deps import get_db, get_scan_token
from app.models import ScanResult, ScanRun
from app.services import scanner

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/scan", tags=["scan"])


@router.post(
    "/daily",
    response_model=schemas.ScanTriggerOut,
    dependencies=[Depends(get_scan_token)],
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_daily_scan(
    db: Session = Depends(get_db),
) -> schemas.ScanTriggerOut:
    """Trigger a full-market scan synchronously.

    Protected by ``X-Scan-Token``. The scan runs inline; for large markets it
    may take a few minutes. Returns the finished run summary.
    """
    run = scanner.run_scan(db)
    return schemas.ScanTriggerOut(
        run_id=run.id,
        status=run.status,
        message=(
            f"扫描完成：共 {run.total} 只，优质标的 {run.quality_count} 只"
            if run.status == "done"
            else f"扫描失败：{run.error or '未知错误'}"
        ),
    )


@router.get("/runs", response_model=list[schemas.ScanRunOut])
def list_runs(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[schemas.ScanRunOut]:
    """List recent scan runs, newest first."""
    rows = (
        db.query(ScanRun)
        .order_by(desc(ScanRun.started_at))
        .limit(limit)
        .all()
    )
    return [schemas.ScanRunOut.model_validate(r) for r in rows]


@router.get("/runs/{run_id}", response_model=schemas.ScanRunDetailOut)
def get_run(
    run_id: int,
    grade: str | None = Query(
        None, description="只看某评级：quality / watch"
    ),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> schemas.ScanRunDetailOut:
    """Get one scan run with its (filtered, paginated) results."""
    run = db.get(ScanRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到扫描记录: {run_id}",
        )

    query = db.query(ScanResult).filter(ScanResult.run_id == run_id)
    if grade:
        query = query.filter(ScanResult.grade == grade)
    query = query.order_by(desc(ScanResult.score)).limit(limit).offset(offset)
    rows = query.options(selectinload(ScanResult.stock)).all()

    return schemas.ScanRunDetailOut(
        **schemas.ScanRunOut.model_validate(run).model_dump(),
        results=[
            schemas.ScanResultOut(
                stock_code=r.stock_code,
                stock_name=r.stock.name if r.stock else "",
                score=r.score,
                grade=r.grade,
                factors=r.factors or {},
            )
            for r in rows
        ],
    )
