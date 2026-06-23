"""Stock-related endpoints: search and single-stock score."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, status

from app import schemas
from app.services import factor, tickflow_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/stocks", tags=["stocks"])


@router.get("/search", response_model=list[schemas.StockOut])
def search(
    q: str = Query(..., min_length=1, description="代码或名称关键字"),
) -> list[schemas.StockOut]:
    """Search A-shares by code or name prefix/contains."""
    try:
        stocks = tickflow_client.search_stocks(q)
    except Exception as exc:  # noqa: BLE001
        logger.exception("stock search failed: q=%s", q)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"数据源查询失败: {exc}",
        ) from exc
    return [
        schemas.StockOut(
            code=s["code"],
            name=s.get("name", ""),
            market=s.get("market", "") or tickflow_client.guess_market(s["code"]),
        )
        for s in stocks
    ]


@router.get("/{code}/score", response_model=schemas.ScoreOut)
def score(code: str) -> schemas.ScoreOut:
    """Score a single stock in real time (TickFlow fetched live, not cached)."""
    try:
        quote = tickflow_client.get_stock_quote(code)
    except Exception as exc:  # noqa: BLE001
        logger.exception("quote fetch failed: code=%s", code)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"数据源查询失败: {exc}",
        ) from exc

    if quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到股票代码: {code}",
        )

    result = factor.compute_score_from_quote(quote)
    return schemas.ScoreOut(
        code=quote["code"],
        name=quote.get("name", ""),
        market=quote.get("market", "") or tickflow_client.guess_market(quote["code"]),
        score=result.score,
        grade=result.grade,
        factors=result.factors,
    )
