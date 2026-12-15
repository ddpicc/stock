"""Recommendation performance endpoints."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import schemas
from app.deps import get_db
from app.services import recommendation

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


def _event_out(item) -> schemas.RecommendationEventOut:
    event = item.event
    return schemas.RecommendationEventOut(
        event_id=event.event_id,
        algorithm=event.algorithm,
        signal_type=event.signal_type,
        event_kind=event.event_kind,
        stock_code=event.stock_code,
        stock_name=event.stock_name,
        trade_date=event.trade_date,
        entry_date=event.entry_date,
        entry_price=event.entry_price,
        entry_price_raw=event.entry_price_raw,
        composite=event.composite,
        windows=[
            schemas.RecommendationWindowOut(
                window=window.window,
                end_date=window.end_date,
                end_price=window.end_price,
                return_value=window.return_value,
                status=window.status,
                reason=window.reason,
            )
            for window in item.windows.values()
        ],
    )


@router.get("/summary", response_model=schemas.RecommendationSummaryOut)
def summary(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    algorithm: str | None = Query(default=None),
    signal_type: str | None = Query(default=None),
    composite: bool | None = Query(default=None),
    alpha: float = Query(default=0.05, gt=0, lt=1),
    min_sample: int = Query(default=20, ge=2, le=1000),
    event_limit: int = Query(default=300, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> schemas.RecommendationSummaryOut:
    end = end_date or date.today()
    start = start_date or end - timedelta(days=30)
    if start > end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date 不能晚于 end_date",
        )
    result, events, _ = recommendation.build_performance_cached(
        db,
        start,
        end,
        algorithm=algorithm,
        signal_type=signal_type,
        composite=composite,
        alpha=alpha,
        min_sample=min_sample,
    )

    valid_events = [
        item
        for item in events
        if any(window.status == "valid" for window in item.windows.values())
    ]
    pending_events = [
        item
        for item in events
        if any(window.status == "pending" for window in item.windows.values())
        and not any(window.status == "valid" for window in item.windows.values())
    ]
    invalid_events = [
        item
        for item in events
        if all(window.status == "invalid" for window in item.windows.values())
    ]
    for group in (valid_events, pending_events, invalid_events):
        group.sort(
            key=lambda item: (
                item.event.trade_date,
                item.event.algorithm,
                item.event.stock_code,
            ),
            reverse=True,
        )
    selected_events = (
        valid_events + pending_events + invalid_events
    )[:event_limit]
    return schemas.RecommendationSummaryOut(
        event_count=len(events),
        valid_count=len(valid_events),
        pending_count=len(pending_events),
        invalid_count=len(invalid_events),
        groups=[
            schemas.RecommendationGroupOut(
                algorithm=group.algorithm,
                signal_type=group.signal_type,
                window=group.window,
                n=group.n,
                mean_return=group.mean_return,
                win_rate=group.win_rate,
                profit_loss_ratio=group.profit_loss_ratio,
                lag=group.lag,
                omega=group.omega,
                t_stat=group.t_stat,
                p_value=group.p_value,
                t_stat_iid=group.t_stat_iid,
                p_value_iid=group.p_value_iid,
                significant=group.significant,
                sample_sufficient=group.sample_sufficient,
            )
            for group in result.groups
        ],
        alpha_iid=result.alpha_iid,
        alpha_nw=result.alpha_nw,
        delta_alpha=result.delta_alpha,
        alpha0=result.alpha0,
        min_sample=result.min_sample,
        events=[_event_out(item) for item in selected_events],
    )


@router.get("/events", response_model=list[schemas.RecommendationEventOut])
def events(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    algorithm: str | None = Query(default=None),
    signal_type: str | None = Query(default=None),
    composite: bool | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[schemas.RecommendationEventOut]:
    end = end_date or date.today()
    start = start_date or end - timedelta(days=30)
    _, evaluated, _ = recommendation.build_performance_cached(
        db,
        start,
        end,
        algorithm=algorithm,
        signal_type=signal_type,
        composite=composite,
    )
    evaluated.sort(
        key=lambda item: (
            item.event.trade_date,
            item.event.algorithm,
            item.event.stock_code,
        ),
        reverse=True,
    )
    return [_event_out(item) for item in evaluated[offset : offset + limit]]


@router.get("/events/{event_id}", response_model=schemas.RecommendationEventOut)
def event_detail(
    event_id: str,
    db: Session = Depends(get_db),
) -> schemas.RecommendationEventOut:
    # The id embeds the recommendation date; use a small window around it.
    parts = event_id.split(":")
    if len(parts) < 4:
        raise HTTPException(status_code=400, detail="event_id 格式不正确")
    try:
        trade_date = date.fromisoformat(parts[-1])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="event_id 日期不正确") from exc
    _, evaluated, _ = recommendation.build_performance_cached(
        db,
        trade_date,
        trade_date,
    )
    for item in evaluated:
        if item.event.event_id == event_id:
            return _event_out(item)
    raise HTTPException(status_code=404, detail="推荐事件不存在")
