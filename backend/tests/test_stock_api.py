from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.deps import get_db
from app.main import app
from app.algorithm.engine import DailyInput
from app.models import Stock
from app.services import factor, market_data, tushare_client


def test_single_stock_score_endpoint(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as db:
            yield db

    def fake_sync(db, code):
        stock = Stock(
            code=code,
            symbol=f"{code}.SH",
            name="示例股票",
            market="沪",
        )
        db.add(stock)
        db.commit()
        return stock

    monkeypatch.setattr(market_data, "sync_single_stock", fake_sync)
    monkeypatch.setattr(
        market_data,
        "aligned_daily_inputs",
        lambda db, stock: tuple(
            DailyInput(
                trade_date=date(2026, 6, day),
                open=10 + day,
                high=11 + day,
                low=9 + day,
                close=10.5 + day,
                volume=1000 + day,
                amount=10000 + day,
                net_amount=100 + day,
            )
            for day in range(1, 24)
        ),
    )
    monkeypatch.setattr(
        factor,
        "compute_for_stock",
        lambda db, stock: factor.FactorResult(
            score=82,
            grade="quality",
            trade_date=date(2026, 6, 23),
            algorithm_version="100002-v1",
            trend_score=80,
            momentum_score=75,
            slope=0.01,
            factors={"verified": True},
        ),
    )
    monkeypatch.setattr(factor, "persist_snapshot", lambda db, stock, result: None)
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/stocks/600000/score")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["grade"] == "quality"
    assert response.json()["data_sources"]["money_flow"] == "tushare_moneyflow"
    assert response.json()["price_bars"]
    assert response.json()["data_summary"]["latest_close"] == 33.5


def test_stock_search_endpoint_supports_name_fuzzy(monkeypatch):
    monkeypatch.setattr(
        tushare_client,
        "search_stocks",
        lambda q: [
            {"code": "000001", "name": "平安银行", "market": "主板"},
            {"code": "600000", "name": "浦发银行", "market": "主板"},
        ],
    )

    with TestClient(app) as client:
        response = client.get("/api/stocks/search", params={"q": "银行"})

    assert response.status_code == 200
    assert response.json()[0]["name"] == "平安银行"
    assert response.json()[1]["market"] == "主板"
