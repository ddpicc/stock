"""Market scan endpoints."""
from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import schemas
from app.config import settings
from app.database import SessionLocal
from app.deps import get_db, require_scan_token
from app.models import ScanResult, ScanRun
from app.services import scanner
from app.services.errors import ScanAlreadyRunningError

router = APIRouter(prefix="/scan", tags=["scan"])
logger = logging.getLogger(__name__)
_active_run_ids: set[int] = set()
_active_run_lock = threading.Lock()


@router.post(
    "/run",
    response_model=schemas.ScanTriggerOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_scan_token)],
)
def run_scan(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> schemas.ScanTriggerOut:
    try:
        run = scanner.enqueue_scan(db, idempotent_done=True)
        _schedule_scan(background_tasks, run.id)
        return _trigger_out(run)
    except ScanAlreadyRunningError as exc:
        # cron 幂等路径下理论上不会发生（done 会直接返回），防御性返回当前进行中的 run
        _schedule_scan(background_tasks, exc.run.id)
        return _trigger_out(exc.run)
    except SQLAlchemyError as exc:
        _raise_db_unavailable("daily market scan", exc)


@router.post(
    "/manual",
    response_model=schemas.ScanTriggerOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_scan_manual(
    background_tasks: BackgroundTasks,
    payload: schemas.ScanTriggerIn | None = Body(default=None),
    db: Session = Depends(get_db),
) -> schemas.ScanTriggerOut:
    try:
        run = scanner.enqueue_scan(
            db,
            None if payload is None else payload.trade_date,
        )
    except ScanAlreadyRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        _raise_db_unavailable("manual market scan", exc)
    _schedule_scan(background_tasks, run.id)
    return _trigger_out(run)


def _trigger_out(run: ScanRun) -> schemas.ScanTriggerOut:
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
    trade_date: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> schemas.ScanLatestOut:
    target_date = None
    fallback_applied = False
    if trade_date:
        try:
            target_date = schemas.ScanTriggerIn(trade_date=trade_date).trade_date
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="trade_date 必须是 YYYY-MM-DD",
            ) from exc
    try:
        run = scanner.completed_run_for_date(db, target_date)
        if target_date is not None and run is None and not scanner.is_trade_date(target_date):
            run = scanner.latest_completed_run_on_or_before(db, target_date)
            fallback_applied = run is not None
        if run is None:
            return schemas.ScanLatestOut(
                requested_trade_date=target_date,
                resolved_trade_date=None,
                fallback_applied=False,
                run=None,
                results=[],
                macd_buy_results=[],
                macd_buy_active_results=[],
                macd_turning_up_results=[],
                macd_both_signal_results=[],
                macd_both_open_results=[],
            )
        rows = scanner.top_results(db, run.id, limit)
        # No scored rows means all derived signal sets are necessarily empty.
        # Besides avoiding needless queries this keeps fallback reads resilient
        # when a historical run has no attached result rows.
        if rows:
            macd_rows = scanner.macd_buy_results(db, run.id, limit)
            macd_active_rows = scanner.macd_buy_active_results(db, run.id, limit)
            macd_turning_up_rows = scanner.macd_turning_up_results(db, run.id, limit)
            macd_both_signal_rows = scanner.macd_both_signal_results(db, run.id, limit)
            macd_both_open_rows = scanner.macd_both_open_results(db, run.id, limit)
        else:
            macd_rows = macd_active_rows = macd_turning_up_rows = []
            macd_both_signal_rows = macd_both_open_rows = []
        return schemas.ScanLatestOut(
            requested_trade_date=target_date,
            resolved_trade_date=run.trade_date,
            fallback_applied=fallback_applied,
            run=schemas.ScanRunOut.model_validate(run),
            results=[_result_out(row) for row in rows],
            macd_buy_results=[_result_out(row) for row in macd_rows],
            macd_buy_active_results=[_result_out(row) for row in macd_active_rows],
            macd_turning_up_results=[_result_out(row) for row in macd_turning_up_rows],
            macd_both_signal_results=[_result_out(row) for row in macd_both_signal_rows],
            macd_both_open_results=[_result_out(row) for row in macd_both_open_rows],
        )
    except SQLAlchemyError as exc:
        _raise_db_unavailable("latest market scan query", exc)


@router.get("/trade-dates", response_model=schemas.ScanTradeDatesOut)
def trade_dates(
    limit: int = Query(default=120, ge=1, le=365),
) -> schemas.ScanTradeDatesOut:
    return schemas.ScanTradeDatesOut(trade_dates=scanner.recent_trade_dates(limit))


@router.get("/runs", response_model=list[schemas.ScanRunOut])
def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[schemas.ScanRunOut]:
    try:
        return [
            schemas.ScanRunOut.model_validate(row)
            for row in scanner.recent_runs(db, limit)
        ]
    except SQLAlchemyError as exc:
        _raise_db_unavailable("market scan run listing", exc)


@router.get("/runs/{run_id}", response_model=schemas.ScanRunOut)
def get_run(run_id: int, db: Session = Depends(get_db)) -> schemas.ScanRunOut:
    try:
        run = scanner.get_run(db, run_id)
        if run is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="扫描任务不存在",
            )
        return schemas.ScanRunOut.model_validate(run)
    except SQLAlchemyError as exc:
        _raise_db_unavailable("market scan run query", exc)


@router.post(
    "/runs/{run_id}/cancel",
    response_model=schemas.ScanRunOut,
)
def cancel_run(
    run_id: int,
    payload: schemas.ScanCancelIn | None = Body(default=None),
    db: Session = Depends(get_db),
) -> schemas.ScanRunOut:
    try:
        run = scanner.cancel_run(
            db,
            run_id,
            None if payload is None else payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        _raise_db_unavailable("market scan cancellation", exc)
    return schemas.ScanRunOut.model_validate(run)


def recover_unfinished_scan_runs() -> None:
    try:
        with SessionLocal() as db:
            run_ids = [run.id for run in scanner.unfinished_runs(db)]
    except Exception:  # noqa: BLE001
        logger.exception("failed to recover unfinished scan runs")
        return
    for run_id in run_ids:
        with _active_run_lock:
            if run_id in _active_run_ids:
                continue
            _active_run_ids.add(run_id)
        _start_scan_thread(run_id)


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
        macd_buy_triggered_today=row.macd_buy_triggered_today,
        macd_buy_active=row.macd_buy_active,
        macd_turning_up=row.macd_turning_up,
        macd_buy_recent_trigger_date=row.macd_buy_recent_trigger_date,
    )


def _execute_scan_task(run_id: int) -> None:
    try:
        with SessionLocal() as db:
            scanner.execute_scan(db, run_id)
    finally:
        with _active_run_lock:
            _active_run_ids.discard(run_id)


def _schedule_scan(background_tasks: BackgroundTasks, run_id: int) -> None:
    with _active_run_lock:
        if run_id in _active_run_ids:
            return
        _active_run_ids.add(run_id)
    background_tasks.add_task(_start_scan_thread, run_id)


def _start_scan_thread(run_id: int) -> None:
    thread = threading.Thread(
        target=_execute_scan_task,
        args=(run_id,),
        name=f"scan-run-{run_id}",
        daemon=True,
    )
    thread.start()


def _raise_db_unavailable(action: str, exc: SQLAlchemyError) -> None:
    logger.exception("%s failed because database is unavailable", action)
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="数据库暂时不可用，请稍后重试",
    ) from exc
