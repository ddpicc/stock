from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.algorithm.engine import DailyInput
from app.database import Base
from app.models import DailyBar, MoneyFlow, Stock
from app.services import market_data
from app.services.errors import DataIncompleteError
from app.services.market_data import build_scoring_input


def test_build_scoring_input_aligns_bars_and_money_flow_by_date():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    start = date(2026, 1, 1)

    with Session(engine) as db:
        stock = Stock(
            code="600000",
            symbol="600000.SH",
            name="浦发银行",
            market="沪",
        )
        db.add(stock)
        for offset in range(85):
            trade_date = start + timedelta(days=offset)
            db.add(
                DailyBar(
                    stock_code=stock.code,
                    trade_date=trade_date,
                    open=10,
                    high=11,
                    low=9,
                    close=10.5,
                    volume=1000,
                    amount=10500,
                )
            )
            if offset >= 2:
                db.add(
                    MoneyFlow(
                        stock_code=stock.code,
                        trade_date=trade_date,
                        net_amount=100 + offset,
                        raw={},
                    )
                )
        db.commit()

        scoring_input = build_scoring_input(db, stock)

    assert len(scoring_input.rows) == 83
    assert scoring_input.rows[0].trade_date == start + timedelta(days=2)
    assert scoring_input.rows[-1].net_amount == 184


def test_single_stock_sync_uses_tickflow_and_tushare(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    first = date(2026, 6, 19)
    second = date(2026, 6, 22)

    with Session(engine) as db:
        monkeypatch.setattr(
            market_data.tickflow_client,
            "get_stock_instrument",
            lambda code: {
                "code": code,
                "symbol": f"{code}.SH",
                "name": "浦发银行",
                "ext": {"listing_date": "1999-11-10"},
            },
        )
        monkeypatch.setattr(
            market_data.tickflow_client, "get_daily_klines", lambda symbol, count: [
                {
                    "trade_date": first,
                    "open": 10,
                    "high": 11,
                    "low": 9,
                    "close": 10.5,
                    "volume": 1000,
                    "amount": 10500,
                },
                {
                    "trade_date": second,
                    "open": 10.5,
                    "high": 11,
                    "low": 10,
                    "close": 10.8,
                    "volume": 1100,
                    "amount": 11880,
                },
            ]
        )
        monkeypatch.setattr(
            market_data.tushare_client, "get_money_flow_history", lambda symbol, **kwargs: [
                {
                    "trade_date": first,
                    "net_amount": 100,
                    "raw": {},
                },
                {
                    "trade_date": second,
                    "net_amount": 120,
                    "raw": {},
                },
            ]
        )

        stock = market_data.sync_single_stock(db, "600000")
        flow_rows = db.query(MoneyFlow).order_by(MoneyFlow.trade_date).all()
        symbol = stock.symbol

    assert symbol == "600000.SH"
    assert [item.net_amount for item in flow_rows] == [100, 120]
    assert all(item.source == "tushare_moneyflow" for item in flow_rows)


def test_tushare_aligned_daily_inputs_apply_forward_adjustment(monkeypatch):
    stock = Stock(code="600000", symbol="600000.SH", name="浦发银行", market="主板")
    first = date(2026, 6, 24)
    second = date(2026, 6, 25)
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_daily_history",
        lambda symbol, start_date, end_date: [
            {
                "ts_code": symbol,
                "trade_date": first,
                "open": 10,
                "high": 11,
                "low": 9,
                "close": 10,
                "volume": 100,
                "amount": 1000,
            },
            {
                "ts_code": symbol,
                "trade_date": second,
                "open": 20,
                "high": 22,
                "low": 18,
                "close": 20,
                "volume": 200,
                "amount": 4000,
            },
        ],
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_adj_factor_history",
        lambda symbol, start_date, end_date: [
            {"ts_code": symbol, "trade_date": first, "adj_factor": 2.0},
            {"ts_code": symbol, "trade_date": second, "adj_factor": 4.0},
        ],
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_money_flow_history",
        lambda symbol, days, end_date=None: [
            {"trade_date": first, "net_amount": 10.0, "raw": {}},
            {"trade_date": second, "net_amount": 20.0, "raw": {}},
        ],
    )

    rows = market_data.tushare_aligned_daily_inputs(stock, first, second)

    assert rows[0].close == 5
    assert rows[1].close == 20
    assert rows[1].net_amount == 20


def test_sync_stock_from_tushare_uses_stock_basic_cache(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_stock_basic_by_code",
        lambda code: {
            "code": code,
            "ts_code": f"{code}.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
    )

    with Session(engine) as db:
        stock = market_data.sync_stock_from_tushare(db, "600000")

    assert stock.symbol == "600000.SH"
    assert stock.metadata_source == "tushare_stock_basic"


def test_recent_minute_inputs_replaces_last_bar_with_rt_min(monkeypatch):
    stock = Stock(code="600000", symbol="600000.SH", name="浦发银行", market="主板")
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_minute_history",
        lambda symbol, freq, start_date, end_date: [
            {
                "ts_code": symbol,
                "trade_time": datetime(2026, 7, 27, 9, 30),
                "open": 10.0,
                "high": 10.1,
                "low": 9.9,
                "close": 10.0,
                "volume": 1000.0,
                "amount": 10000.0,
            },
            {
                "ts_code": symbol,
                "trade_time": datetime(2026, 7, 27, 9, 45),
                "open": 10.1,
                "high": 10.2,
                "low": 10.0,
                "close": 10.1,
                "volume": 1100.0,
                "amount": 11000.0,
            },
        ],
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_realtime_minute_bar",
        lambda symbol, freq: {
            "ts_code": symbol,
            "trade_time": datetime(2026, 7, 27, 9, 45),
            "open": 10.2,
            "high": 10.3,
            "low": 10.1,
            "close": 10.25,
            "volume": 1500.0,
            "amount": 15000.0,
        },
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_adj_factor_history",
        lambda symbol, start_date, end_date: [
            {"ts_code": symbol, "trade_date": date(2026, 7, 27), "adj_factor": 1.0}
        ],
    )

    rows = market_data.recent_minute_inputs(stock, freq="15min", bars=2, end_date=date(2026, 7, 27))

    assert len(rows) == 2
    assert rows[-1].trade_time == datetime(2026, 7, 27, 9, 45)
    assert rows[-1].close == 10.25
    assert rows[-1].amount == 15000.0


def test_recent_minute_inputs_appends_new_rt_min_bar(monkeypatch):
    stock = Stock(code="600000", symbol="600000.SH", name="浦发银行", market="主板")
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_minute_history",
        lambda symbol, freq, start_date, end_date: [
            {
                "ts_code": symbol,
                "trade_time": datetime(2026, 7, 27, 9, 30),
                "open": 10.0,
                "high": 10.1,
                "low": 9.9,
                "close": 10.0,
                "volume": 1000.0,
                "amount": 10000.0,
            },
            {
                "ts_code": symbol,
                "trade_time": datetime(2026, 7, 27, 9, 45),
                "open": 10.1,
                "high": 10.2,
                "low": 10.0,
                "close": 10.1,
                "volume": 1100.0,
                "amount": 11000.0,
            },
        ],
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_realtime_minute_bar",
        lambda symbol, freq: {
            "ts_code": symbol,
            "trade_time": datetime(2026, 7, 27, 10, 0),
            "open": 10.2,
            "high": 10.4,
            "low": 10.2,
            "close": 10.35,
            "volume": 1600.0,
            "amount": 16000.0,
        },
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_adj_factor_history",
        lambda symbol, start_date, end_date: [
            {"ts_code": symbol, "trade_date": date(2026, 7, 27), "adj_factor": 1.0}
        ],
    )

    rows = market_data.recent_minute_inputs(stock, freq="15min", bars=3, end_date=date(2026, 7, 27))

    assert len(rows) == 3
    assert rows[-1].trade_time == datetime(2026, 7, 27, 10, 0)
    assert rows[-1].close == 10.35


def test_recent_minute_inputs_raises_when_history_is_short(monkeypatch):
    stock = Stock(code="600000", symbol="600000.SH", name="浦发银行", market="主板")
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_minute_history",
        lambda symbol, freq, start_date, end_date: [
            {
                "ts_code": symbol,
                "trade_time": datetime(2026, 7, 27, 9, 30),
                "open": 10.0,
                "high": 10.1,
                "low": 9.9,
                "close": 10.0,
                "volume": 1000.0,
                "amount": 10000.0,
            }
        ],
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_realtime_minute_bar",
        lambda symbol, freq: {
            "ts_code": symbol,
            "trade_time": datetime(2026, 7, 27, 9, 45),
            "open": 10.2,
            "high": 10.3,
            "low": 10.1,
            "close": 10.25,
            "volume": 1500.0,
            "amount": 15000.0,
        },
    )
    monkeypatch.setattr(
        market_data.tushare_client,
        "get_adj_factor_history",
        lambda symbol, start_date, end_date: [
            {"ts_code": symbol, "trade_date": date(2026, 7, 27), "adj_factor": 1.0}
        ],
    )

    with pytest.raises(DataIncompleteError, match="600000 15min 分钟数据不足：实际 2 根，至少需要 3 根"):
        market_data.recent_minute_inputs(stock, freq="15min", bars=3, end_date=date(2026, 7, 27))
