"""Full-market scan orchestration.

Fetches the A-share snapshot, scores every stock, persists results, and returns
the list of quality stocks. Designed to be called from the HTTP scan endpoint
(possibly via a background task).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import ScanResult, ScanRun, Stock
from app.services import factor, tickflow_client

logger = logging.getLogger(__name__)


def run_scan(db: Session) -> ScanRun:
    """Execute one full-market scan and persist its results.

    Returns the finished ``ScanRun`` row. On failure the run is marked
    ``failed`` with the error message captured.
    """
    run = ScanRun(status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        quotes = tickflow_client.get_all_stocks()
        logger.info("scan run=%s fetched %d stocks", run.id, len(quotes))

        quality_count = 0
        results: list[ScanResult] = []
        for quote in quotes:
            code = quote["code"]
            name = quote.get("name", "")
            market = quote.get("market", "") or tickflow_client.guess_market(code)

            # Upsert the stock master row.
            stock = db.get(Stock, code)
            if stock is None:
                stock = Stock(code=code, name=name, market=market)
                db.add(stock)
            else:
                stock.name = name
                stock.market = market

            result = factor.compute_score_from_quote(quote)
            if result.grade == "quality":
                quality_count += 1
            results.append(
                ScanResult(
                    run_id=run.id,
                    stock_code=code,
                    score=result.score,
                    grade=result.grade,
                    factors=result.factors,
                )
            )

        db.add_all(results)
        run.total = len(results)
        run.quality_count = quality_count
        run.status = "done"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        logger.info(
            "scan run=%s done: total=%d quality=%d",
            run.id,
            run.total,
            run.quality_count,
        )
        return run
    except Exception as exc:  # noqa: BLE001 — record any failure on the run
        logger.exception("scan run=%s failed", run.id)
        run.status = "failed"
        run.finished_at = datetime.now(timezone.utc)
        run.error = str(exc)[:500]
        db.commit()
        db.refresh(run)
        return run
