"""Synchronize and assemble normalized scoring data."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.algorithm.engine import DailyInput, ScoringInput
from app.config import settings
from app.models import DailyBar, MoneyFlow, Stock
from app.services import tickflow_client, tushare_client
from app.services.errors import DataIncompleteError, DataSourceError


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    text = str(value).replace("-", "")
    return datetime.strptime(text[:8], "%Y%m%d").date()


def upsert_stock(db: Session, instrument: dict[str, Any]) -> Stock:
    symbol = str(instrument.get("symbol") or "")
    code = str(instrument.get("code") or symbol.split(".", 1)[0])
    ext = instrument.get("ext") or {}
    name = str(instrument.get("name") or "")
    stock = db.get(Stock, code)
    if stock is None:
        stock = Stock(code=code, symbol=symbol)
        db.add(stock)
    stock.symbol = symbol
    stock.name = name
    stock.market = tickflow_client.guess_market(code)
    stock.listing_date = _parse_date(ext.get("listing_date"))
    stock.is_st = "ST" in name.upper()
    stock.metadata_source = "tickflow"
    return stock


def _upsert_daily_bars(
    db: Session, stock_code: str, rows: list[dict[str, Any]]
) -> None:
    if not rows:
        return
    dates = [row["trade_date"] for row in rows]
    existing = {
        row.trade_date: row
        for row in db.query(DailyBar)
        .filter(
            DailyBar.stock_code == stock_code,
            DailyBar.trade_date.in_(dates),
        )
        .all()
    }
    for data in rows:
        bar = existing.get(data["trade_date"])
        if bar is None:
            bar = DailyBar(stock_code=stock_code, trade_date=data["trade_date"])
            db.add(bar)
        for field in ("open", "high", "low", "close", "volume", "amount"):
            setattr(bar, field, data[field])
        bar.adjust = "forward"
        bar.source = "tickflow"


def _upsert_money_flows(
    db: Session, stock_code: str, rows: list[dict[str, Any]]
) -> int:
    normalized = [
        (trade_date, row)
        for row in rows
        if (trade_date := _parse_date(row.get("trade_date"))) is not None
    ]
    if not normalized:
        return 0
    dates = {item[0] for item in normalized}
    existing = {
        item.trade_date: item
        for item in db.query(MoneyFlow)
        .filter(
            MoneyFlow.stock_code == stock_code,
            MoneyFlow.trade_date.in_(dates),
        )
        .all()
    }
    count = 0
    for trade_date, raw in normalized:
        item = existing.get(trade_date)
        if item is None:
            item = MoneyFlow(stock_code=stock_code, trade_date=trade_date)
            db.add(item)
        item.net_amount = float(raw.get("net_amount") or 0)
        rate = raw.get("net_amount_rate")
        item.net_amount_rate = float(rate) if rate is not None else None
        item.source = tushare_client.SOURCE
        item.raw = raw.get("raw") or {}
        count += 1
    return count


def sync_single_stock(db: Session, code: str) -> Stock:
    instrument = tickflow_client.get_stock_instrument(code)
    if not instrument:
        raise DataSourceError(f"TickFlow 未找到股票: {code}")
    stock = upsert_stock(db, instrument)
    db.flush()
    bars = tickflow_client.get_daily_klines(stock.symbol, settings.history_bars)
    _upsert_daily_bars(db, stock.code, bars)
    if bars:
        flows = tushare_client.get_money_flow_history(stock.symbol)
        _upsert_money_flows(db, stock.code, flows)
    db.commit()
    return stock


def build_scoring_input(db: Session, stock: Stock) -> ScoringInput:
    bars = (
        db.query(DailyBar)
        .filter(DailyBar.stock_code == stock.code)
        .order_by(DailyBar.trade_date.asc())
        .all()
    )
    flows = {
        item.trade_date: item
        for item in db.query(MoneyFlow)
        .filter(MoneyFlow.stock_code == stock.code)
        .all()
    }
    aligned = [
        DailyInput(
            trade_date=bar.trade_date,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            amount=bar.amount,
            net_amount=flows[bar.trade_date].net_amount,
        )
        for bar in bars
        if bar.trade_date in flows
    ]
    if len(aligned) < 79:
        raise DataIncompleteError(
            f"{stock.code} 行情与资金流对齐后仅 {len(aligned)} 个交易日，至少需要79日"
        )
    return ScoringInput(
        code=stock.code,
        symbol=stock.symbol,
        name=stock.name,
        listing_date=stock.listing_date,
        is_st=stock.is_st,
        rows=tuple(aligned),
    )


def aligned_daily_inputs(db: Session, stock: Stock) -> tuple[DailyInput, ...]:
    """Return cached aligned OHLCV + money-flow rows for API display."""
    return build_scoring_input(db, stock).rows
