"""Stock search and single-stock score endpoints."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, time
import logging
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import schemas
from app.algorithm import AlgorithmNotConfirmedError, ensure_algorithm_ready
from app.algorithm.engine import MinuteInput
from app.algorithm.turning_points import (
    detect_daily_turning_points,
    detect_minute_turning_points,
)
from app.config import settings
from app.deps import get_db
from app.models import Stock
from app.services import factor, market_data, tickflow_client, tushare_client
from app.services.errors import (
    DataIncompleteError,
    DataSourceConfigurationError,
    DataSourceError,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/stocks", tags=["stocks"])

SCORE_HISTORY_LIMIT = 30
DISPLAY_BAR_LIMIT = 80
TURNING_POINT_CALC_BAR_LIMIT = 180
LOCAL_TIMEZONE = ZoneInfo("Asia/Shanghai")
# Per docs/100003 §5.2: 15min→0.8, 30min→0.7.
PERIOD_LAMBDA = {"15min": 0.8, "30min": 0.7}
# A-share continuous trading sessions, used to detect market-open state.
MARKET_SESSIONS = (
    (time(9, 30), time(11, 30)),
    (time(13, 0), time(15, 0)),
)


@router.get("/search", response_model=list[schemas.StockOut])
def search(
    q: str = Query(..., min_length=1, description="代码或名称关键字"),
) -> list[schemas.StockOut]:
    try:
        stocks = tushare_client.search_stocks(q)
    except Exception as exc:  # noqa: BLE001
        logger.exception("stock search failed: q=%s", q)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"股票搜索失败: {exc}",
        ) from exc
    return [
        schemas.StockOut(
            code=item["code"],
            name=item.get("name", ""),
            market=item.get("market", "")
            or tickflow_client.guess_market(item["code"]),
        )
        for item in stocks
    ]


@router.get("/{code}/score", response_model=schemas.ScoreOut)
def score_stock(
    code: str,
    db: Session = Depends(get_db),
) -> schemas.ScoreOut:
    if not (code.isdigit() and len(code) == 6):
        raise HTTPException(status_code=400, detail="股票代码必须是6位数字")
    try:
        ensure_algorithm_ready()
        stock = db.get(Stock, code)
        if stock is None:
            stock = market_data.sync_stock_from_tushare(db, code)
        latest_snapshot = factor.get_latest_snapshot(db, stock.code)
        if latest_snapshot is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="该股票暂无预计算评分，请先执行扫描或最近1个月历史回填",
            )
        history = factor.list_snapshot_history(
            db,
            stock.code,
            limit=SCORE_HISTORY_LIMIT,
        )
        cached_rows = market_data.aligned_daily_inputs(db, stock)
        calculation_rows = cached_rows
        if not calculation_rows:
            chart_end_date = datetime.now(LOCAL_TIMEZONE).date()
            calculation_rows = market_data.recent_tushare_price_bars(
                stock,
                chart_end_date,
                bars=TURNING_POINT_CALC_BAR_LIMIT,
            )
        display_rows = calculation_rows[-DISPLAY_BAR_LIMIT:]
        display_dates = {row.trade_date for row in display_rows}
        turning_result = detect_daily_turning_points(calculation_rows)
    except HTTPException:
        raise
    except AlgorithmNotConfirmedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except DataSourceConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except DataIncompleteError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except DataSourceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc

    return schemas.ScoreOut(
        code=stock.code,
        name=stock.name,
        market=stock.market,
        score=latest_snapshot.score,
        grade=latest_snapshot.grade,
        factors=latest_snapshot.details,
        trade_date=latest_snapshot.trade_date,
        algorithm_version=latest_snapshot.algorithm_version,
        trend_score=latest_snapshot.trend_score,
        momentum_score=latest_snapshot.momentum_score,
        slope=latest_snapshot.slope,
        data_sources={
            "market": latest_snapshot.market_source,
            "money_flow": latest_snapshot.money_flow_source,
        },
        score_history=[
            schemas.ScoreHistoryPointOut(
                trade_date=item.trade_date,
                score=item.score,
                grade=item.grade,
                trend_score=item.trend_score,
                momentum_score=item.momentum_score,
                slope=item.slope,
            )
            for item in history
        ],
        price_bars=[
            schemas.PriceBarOut(
                trade_date=row.trade_date,
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=row.volume,
                amount=row.amount,
                net_amount=row.net_amount,
            )
            for row in display_rows
        ],
        macd_points=[
            schemas.MacdPointOut(
                trade_date=item.trade_date,
                dif=item.dif,
                dea=item.dea,
                v_dif=item.v_dif,
                a_dif=item.a_dif,
            )
            for item in turning_result.macd_points
            if item.trade_date in display_dates
        ],
        turning_points=[
            schemas.TurningPointOut(
                trade_date=item.trade_date,
                direction=item.direction,
                confidence=item.confidence,
                v_dif=item.v_dif,
                a_dif=item.a_dif,
                dif=item.dif,
                dea=item.dea,
                threshold=item.threshold,
            )
            for item in turning_result.turning_points
            if item.trade_date in display_dates
        ],
        open_position_signals=[
            schemas.OpenPositionSignalPointOut(
                trade_date=item.trade_date,
                active=item.active,
                triggered=item.triggered,
                dif=item.dif,
                dea=item.dea,
                bar=item.bar,
                a_dif=item.a_dif,
                a_dea=item.a_dea,
            )
            for item in turning_result.open_position_signals
            if item.trade_date in display_dates
        ],
        open_position_signal=(
            schemas.OpenPositionSignalSummaryOut(
                trade_date=turning_result.open_position_summary.trade_date,
                active=turning_result.open_position_summary.active,
                triggered_today=turning_result.open_position_summary.triggered_today,
                recent_window_days=turning_result.open_position_summary.recent_window_days,
                recent_trigger_date=turning_result.open_position_summary.recent_trigger_date,
            )
            if turning_result.open_position_summary is not None
            else None
        ),
        data_summary=_summary(display_rows),
        data_complete=bool(display_rows)
        and len(history) >= min(SCORE_HISTORY_LIMIT, len(display_rows)),
        exclusion_reason=None,
    )


def _summary(rows: tuple) -> schemas.ScoreDataSummaryOut | None:
    if not rows:
        return None
    latest = rows[-1]
    previous = rows[-2] if len(rows) >= 2 else None
    change_pct = (
        (latest.close / previous.close - 1.0) * 100.0
        if previous and previous.close
        else None
    )
    recent_60 = rows[-60:]
    recent_10 = rows[-10:]
    return schemas.ScoreDataSummaryOut(
        bars_count=len(rows),
        latest_close=latest.close,
        change_pct=change_pct,
        volume=latest.volume,
        amount=latest.amount,
        net_amount=latest.net_amount,
        net_amount_10d=sum(row.net_amount for row in recent_10),
        high_60d=max(row.high for row in recent_60),
        low_60d=min(row.low for row in recent_60),
    )


def _is_market_open(now: datetime) -> bool:
    """True if ``now`` (Asia/Shanghai) is inside an A-share trading session."""
    # Saturday/Sunday closed.
    if now.weekday() >= 5:
        return False
    current = now.time()
    return any(start <= current <= end for start, end in MARKET_SESSIONS)


@router.get("/{code}/realtime-macd", response_model=schemas.RealtimeMacdOut)
def realtime_macd(
    code: str,
    period: str = Query("30min", pattern="^(15min|30min)$"),
    db: Session = Depends(get_db),
) -> schemas.RealtimeMacdOut:
    """Return realtime minute-level MACD + turning points for one stock.

    Strategy: fetch cached forward-adjusted minute bars (stk_mins, rate-limited
    and reused within the cache window), replace the last (still-forming) bar's
    close with the realtime price from Sina (no token, no rate limit), then
    recompute MACD/turning points over the full series.
    """
    if not (code.isdigit() and len(code) == 6):
        raise HTTPException(status_code=400, detail="股票代码必须是6位数字")
    try:
        ensure_algorithm_ready()
        stock = db.get(Stock, code)
        if stock is None:
            stock = market_data.sync_stock_from_tushare(db, code)

        now = datetime.now(LOCAL_TIMEZONE)
        market_open = _is_market_open(now)
        lam = PERIOD_LAMBDA[period]

        minute_rows = list(
            market_data.recent_minute_inputs(
                stock,
                freq=period,
                bars=settings.realtime_macd_bars,
                end_date=now.date(),
            )
        )
        if not minute_rows:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="该股票暂无分钟K线数据",
            )

        realtime = tushare_client.get_realtime_price(code)
        # Forward-adjust the realtime price to match the historical series.
        # Historical bars are scaled by adj/latest_adj; the realtime price is
        # the latest day's raw price, whose adj == latest_adj, so ratio == 1
        # and no scaling is needed. Replace the last (forming) bar's close.
        minute_rows[-1] = replace(minute_rows[-1], close=realtime["price"])

        result = detect_minute_turning_points(minute_rows, lam=lam)
        summary = result.open_position_summary

        return schemas.RealtimeMacdOut(
            code=stock.code,
            period=period,
            realtime_price=realtime["price"],
            realtime_time=realtime["trade_time"] or now,
            is_market_open=market_open,
            macd_points=[
                schemas.RealtimeMacdPointOut(
                    trade_time=point.trade_date,
                    dif=point.dif,
                    dea=point.dea,
                    v_dif=point.v_dif,
                    a_dif=point.a_dif,
                )
                for point in result.macd_points
            ],
            turning_points=[
                schemas.RealtimeTurningPointOut(
                    trade_time=point.trade_date,
                    direction=point.direction,
                    confidence=point.confidence,
                    v_dif=point.v_dif,
                    a_dif=point.a_dif,
                    dif=point.dif,
                    dea=point.dea,
                    threshold=point.threshold,
                )
                for point in result.turning_points
            ],
            open_position_signal=(
                schemas.OpenPositionSignalSummaryOut(
                    trade_date=summary.trade_date,
                    active=summary.active,
                    triggered_today=summary.triggered_today,
                    recent_window_days=summary.recent_window_days,
                    recent_trigger_date=summary.recent_trigger_date,
                )
                if summary is not None
                else None
            ),
        )
    except HTTPException:
        raise
    except AlgorithmNotConfirmedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except DataSourceConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except DataIncompleteError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except DataSourceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
