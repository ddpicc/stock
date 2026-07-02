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
from app.models import FactorSnapshot, Stock
from app.services import market_data, tushare_client


def test_single_stock_score_endpoint_reads_latest_snapshot(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as db:
            yield db

    with Session(engine) as db:
        stock = Stock(
            code="600000",
            symbol="600000.SH",
            name="示例股票",
            market="主板",
            metadata_source="tushare_stock_basic",
        )
        db.add(stock)
        db.add_all(
            [
                FactorSnapshot(
                    stock_code="600000",
                    trade_date=date(2026, 6, 24),
                    algorithm_version="100002-v1",
                    score=78,
                    grade="watch",
                    trend_score=75,
                    momentum_score=70,
                    slope=0.01,
                    details={"day": 1},
                    market_source="tushare_daily_adj_factor",
                    money_flow_source="tushare_moneyflow",
                ),
                FactorSnapshot(
                    stock_code="600000",
                    trade_date=date(2026, 6, 25),
                    algorithm_version="100002-v1",
                    score=82,
                    grade="quality",
                    trend_score=80,
                    momentum_score=75,
                    slope=0.02,
                    details={"day": 2},
                    market_source="tushare_daily_adj_factor",
                    money_flow_source="tushare_moneyflow",
                ),
            ]
        )
        db.commit()

    monkeypatch.setattr(
        market_data,
        "sync_stock_from_tushare",
        lambda db, code: db.get(Stock, code),
    )
    monkeypatch.setattr(
        market_data,
        "recent_tushare_price_bars",
        lambda stock, end_date, bars: tuple(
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
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/stocks/600000/score")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["grade"] == "quality"
    assert body["data_sources"]["market"] == "tushare_daily_adj_factor"
    assert len(body["score_history"]) == 2
    assert body["score_history"][-1]["trade_date"] == "2026-06-25"
    assert body["price_bars"]
    assert len(body["macd_points"]) == len(body["price_bars"])
    assert "turning_points" in body
    assert body["data_summary"]["latest_close"] == 33.5


def test_single_stock_score_endpoint_returns_404_without_snapshot(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as db:
            yield db

    with Session(engine) as db:
        db.add(
            Stock(
                code="600000",
                symbol="600000.SH",
                name="示例股票",
                market="主板",
                metadata_source="tushare_stock_basic",
            )
        )
        db.commit()

    monkeypatch.setattr(
        market_data,
        "sync_stock_from_tushare",
        lambda db, code: db.get(Stock, code),
    )
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/stocks/600000/score")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert "暂无预计算评分" in response.json()["detail"]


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
