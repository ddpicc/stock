from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models import DailyBar, MoneyFlow, Stock
from app.services import market_data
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
            market_data.tushare_client, "get_money_flow_history", lambda symbol: [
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
