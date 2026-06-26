"""Stock search and single-stock score endpoints."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import schemas
from app.algorithm import AlgorithmNotConfirmedError
from app.deps import get_db
from app.services import factor, market_data, tickflow_client, tushare_client
from app.services.errors import (
    DataIncompleteError,
    DataSourceConfigurationError,
    DataSourceError,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/stocks", tags=["stocks"])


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
        from app.algorithm import ensure_algorithm_ready

        ensure_algorithm_ready()
        stock = market_data.sync_single_stock(db, code)
        result = factor.compute_for_stock(db, stock)
        factor.persist_snapshot(db, stock, result)
        db.commit()
        display_rows = market_data.aligned_daily_inputs(db, stock)[-80:]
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
        score=result.score,
        grade=result.grade,
        factors=result.factors,
        trade_date=result.trade_date,
        algorithm_version=result.algorithm_version,
        trend_score=result.trend_score,
        momentum_score=result.momentum_score,
        slope=result.slope,
        data_sources={
            "market": "tickflow",
            "money_flow": tushare_client.SOURCE,
        },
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
        data_summary=_summary(display_rows),
        exclusion_reason=result.exclusion_reason,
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
