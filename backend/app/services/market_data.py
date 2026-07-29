"""Synchronize and assemble normalized scoring data."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
import math
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.algorithm.engine import DailyInput, MinuteInput, ScoringInput
from app.config import settings
from app.models import DailyBar, MoneyFlow, Stock
from app.services import tickflow_client, tushare_client
from app.services.errors import DataIncompleteError, DataSourceError


DEFAULT_DISPLAY_BARS = 80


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


def upsert_stock_from_tushare(db: Session, basic: dict[str, Any]) -> Stock:
    code = str(basic.get("code") or "")
    symbol = str(basic.get("ts_code") or "")
    if not code or not symbol:
        raise DataSourceError("Tushare 股票基础信息缺少 code 或 ts_code")
    stock = db.get(Stock, code)
    if stock is None:
        stock = Stock(code=code, symbol=symbol)
        db.add(stock)
    name = str(basic.get("name") or "")
    stock.symbol = symbol
    stock.name = name
    stock.market = str(basic.get("market") or "")
    stock.listing_date = _parse_date(basic.get("list_date"))
    stock.is_st = "ST" in name.upper()
    stock.metadata_source = "tushare_stock_basic"
    return stock


def sync_stock_from_tushare(db: Session, code: str) -> Stock:
    basic = tushare_client.get_stock_basic_by_code(code)
    if not basic:
        raise DataSourceError(f"Tushare 未找到股票: {code}")
    stock = upsert_stock_from_tushare(db, basic)
    db.commit()
    db.refresh(stock)
    return stock


def latest_adj_factor(
    factors: dict[date, float], trade_dates: Iterable[date]
) -> float | None:
    for trade_date in reversed(list(trade_dates)):
        factor = factors.get(trade_date)
        if factor and factor > 0:
            return factor
    return None


# Shared by Tushare batch scan and single-stock display paths.
def aligned_rows(
    trade_dates: Iterable[date],
    daily_rows: dict[date, dict[str, Any]],
    adj_factors: dict[date, float],
    flows: dict[date, float],
    latest_adj: float | None,
) -> list[DailyInput]:
    if not latest_adj:
        return []
    rows: list[DailyInput] = []
    for trade_date in trade_dates:
        daily = daily_rows.get(trade_date)
        adj = adj_factors.get(trade_date)
        flow = flows.get(trade_date)
        if not daily or not adj or flow is None:
            continue
        ratio = adj / latest_adj
        rows.append(
            DailyInput(
                trade_date=trade_date,
                open=daily["open"] * ratio,
                high=daily["high"] * ratio,
                low=daily["low"] * ratio,
                close=daily["close"] * ratio,
                volume=daily["volume"],
                amount=daily["amount"],
                net_amount=flow,
            )
        )
    return rows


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


def _cached_aligned_daily_inputs(db: Session, stock: Stock) -> tuple[DailyInput, ...]:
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
    return tuple(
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
    )


def build_scoring_input(db: Session, stock: Stock) -> ScoringInput:
    aligned = _cached_aligned_daily_inputs(db, stock)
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
        rows=aligned,
    )


def aligned_daily_inputs(db: Session, stock: Stock) -> tuple[DailyInput, ...]:
    """Return cached aligned OHLCV + money-flow rows for API display."""
    return _cached_aligned_daily_inputs(db, stock)


def tushare_aligned_daily_inputs(
    stock: Stock,
    start_date: date,
    end_date: date,
) -> tuple[DailyInput, ...]:
    daily = tushare_client.get_daily_history(stock.symbol, start_date, end_date)
    factors = tushare_client.get_adj_factor_history(stock.symbol, start_date, end_date)
    lookback_days = max((end_date - start_date).days + 5, 40)
    flows = tushare_client.get_money_flow_history(
        stock.symbol,
        days=lookback_days,
        end_date=end_date,
    )
    trade_dates = sorted({row["trade_date"] for row in daily})
    daily_by_date = {row["trade_date"]: row for row in daily}
    factor_by_date = {row["trade_date"]: row["adj_factor"] for row in factors}
    flow_by_date = {row["trade_date"]: row["net_amount"] for row in flows}
    rows = aligned_rows(
        trade_dates,
        daily_by_date,
        factor_by_date,
        flow_by_date,
        latest_adj_factor(factor_by_date, trade_dates),
    )
    return tuple(rows)


def recent_tushare_price_bars(
    stock: Stock,
    end_date: date,
    bars: int = DEFAULT_DISPLAY_BARS,
) -> tuple[DailyInput, ...]:
    start_date = end_date - timedelta(days=max(bars * 2, 90))
    rows = tushare_aligned_daily_inputs(stock, start_date, end_date)
    if not rows:
        return tuple()
    return rows[-bars:]


# How many natural days to span when fetching minute bars so that `bars` of
# them are available. A-share has 4 trading hours per session; 15min -> 16
# bars/day, 30min -> 8 bars/day. We over-fetch calendar days then trim.
def _minute_lookback_calendar_days(freq: str, bars: int) -> int:
    bars_per_day = {"5min": 48, "15min": 16, "30min": 8, "60min": 4}.get(freq, 16)
    trading_days_needed = math.ceil(bars / bars_per_day)
    # 1 natural day ≈ 0.7 trading days; add a 30% safety margin.
    return max(int(trading_days_needed / 0.7 * 1.3), 10)


def _ensure_minute_history_complete(
    stock: Stock,
    *,
    freq: str,
    bars: int,
    rows: Sequence[MinuteInput],
) -> tuple[MinuteInput, ...]:
    if len(rows) < bars:
        raise DataIncompleteError(
            f"{stock.code} {freq} 分钟数据不足：实际 {len(rows)} 根，至少需要 {bars} 根"
        )
    return tuple(rows[-bars:])


def recent_minute_inputs(
    stock: Stock,
    *,
    freq: str,
    bars: int,
    end_date: date | None = None,
) -> tuple[MinuteInput, ...]:
    """Return forward-adjusted minute bars for one stock.

    Uses cached historical minute bars as the MACD backbone, then splices in the
    latest realtime minute bar from ``rt_min`` so the tail bar updates during
    market hours without changing the downstream MACD / turning-point algorithm.
    """
    if freq not in tushare_client.SUPPORTED_MINUTE_FREQS:
        raise ValueError(f"不支持的分钟周期: {freq}")
    end_date = end_date or date.today()
    start_date = end_date - timedelta(days=_minute_lookback_calendar_days(freq, bars))
    raw_rows = list(
        tushare_client.get_minute_history(stock.symbol, freq, start_date, end_date)
    )
    try:
        realtime_row = tushare_client.get_realtime_minute_bar(stock.symbol, freq)
    except DataSourceError:
        realtime_row = None
    if realtime_row is not None:
        if raw_rows and raw_rows[-1]["trade_time"] == realtime_row["trade_time"]:
            raw_rows[-1] = realtime_row
        else:
            raw_rows.append(realtime_row)
    if not raw_rows:
        raise DataIncompleteError(
            f"{stock.code} {freq} 分钟数据不足：实际 0 根，至少需要 {bars} 根"
        )

    adj_rows = tushare_client.get_adj_factor_history(
        stock.symbol, start_date, end_date
    )
    adj_by_date = {row["trade_date"]: row["adj_factor"] for row in adj_rows}
    if not adj_by_date:
        raise DataIncompleteError(f"{stock.code} 未取得复权因子，无法做分钟复权")
    latest_adj = latest_adj_factor(adj_by_date, sorted(adj_by_date))
    if not latest_adj:
        raise DataIncompleteError(f"{stock.code} 未取得有效复权因子")

    minute_inputs: list[MinuteInput] = []
    for raw in raw_rows:
        adj = adj_by_date.get(raw["trade_time"].date())
        if not adj:
            continue
        ratio = adj / latest_adj
        minute_inputs.append(
            MinuteInput(
                trade_time=raw["trade_time"],
                open=raw["open"] * ratio,
                high=raw["high"] * ratio,
                low=raw["low"] * ratio,
                close=raw["close"] * ratio,
                volume=raw["volume"],
                amount=raw["amount"],
            )
        )
    minute_inputs.sort(key=lambda row: row.trade_time)
    deduped: list[MinuteInput] = []
    for row in minute_inputs:
        if deduped and deduped[-1].trade_time == row.trade_time:
            deduped[-1] = row
        else:
            deduped.append(row)
    return _ensure_minute_history_complete(stock, freq=freq, bars=bars, rows=deduped)
