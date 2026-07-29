from __future__ import annotations

from datetime import date, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.deps import get_db
from app.main import app
from app.algorithm.engine import DailyInput, MinuteInput
from app.models import DailyBar, FactorSnapshot, MoneyFlow, Stock
from app.services import market_data, tushare_client
from app.services.errors import DataIncompleteError


def _disable_scan_recovery(monkeypatch):
    monkeypatch.setattr("app.api.scan.recover_unfinished_scan_runs", lambda: None)


def test_single_stock_score_endpoint_reads_cached_market_data(monkeypatch):
    _disable_scan_recovery(monkeypatch)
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
                DailyBar(
                    stock_code="600000",
                    trade_date=date(2026, 6, 24),
                    open=10,
                    high=11,
                    low=9,
                    close=10.5,
                    volume=1000,
                    amount=10000,
                    source="tickflow",
                    adjust="forward",
                ),
                MoneyFlow(
                    stock_code="600000",
                    trade_date=date(2026, 6, 24),
                    net_amount=100,
                    raw={},
                    source="tushare_moneyflow",
                ),
            ]
        )
        db.commit()

    def fail_sync(*args, **kwargs):
        raise AssertionError("sync_stock_from_tushare should not run when stock exists")

    monkeypatch.setattr(market_data, "sync_stock_from_tushare", fail_sync)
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
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/stocks/600000/score")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["grade"] == "quality"
    assert body["score_history"]
    assert body["price_bars"]
    assert body["macd_points"]
    assert "turning_points" in body
    assert body["open_position_signals"]
    assert body["open_position_signal"] is not None
    assert body["open_position_signal"]["recent_window_days"] == 5
    assert "recent_trigger_date" in body["open_position_signal"]
    first_signal = body["open_position_signals"][0]
    assert "bar" in first_signal
    assert "a_dea" in first_signal
    assert "triggered" in first_signal


def test_single_stock_score_endpoint_falls_back_to_tushare_display_bars(
    monkeypatch,
):
    _disable_scan_recovery(monkeypatch)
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
                code="300001",
                symbol="300001.SZ",
                name="示例股票",
                market="主板",
                metadata_source="tushare_stock_basic",
            )
        )
        db.add(
            FactorSnapshot(
                stock_code="300001",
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
            )
        )
        db.commit()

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
            response = client.get("/api/stocks/300001/score")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["score"] == 82
    assert body["price_bars"]
    assert body["macd_points"]
    assert body["data_summary"] is not None
    assert body["data_complete"] is False


def test_single_stock_score_endpoint_returns_404_without_snapshot(monkeypatch):
    _disable_scan_recovery(monkeypatch)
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


def test_realtime_macd_endpoint_uses_latest_minute_bar(monkeypatch):
    _disable_scan_recovery(monkeypatch)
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
        "recent_minute_inputs",
        lambda stock, freq, bars, end_date: (
            MinuteInput(
                trade_time=datetime(2026, 7, 27, 9, 30),
                open=10.0,
                high=10.1,
                low=9.9,
                close=10.0,
                volume=1000.0,
                amount=10000.0,
            ),
            MinuteInput(
                trade_time=datetime(2026, 7, 27, 9, 45),
                open=10.2,
                high=10.3,
                low=10.1,
                close=10.25,
                volume=1500.0,
                amount=15000.0,
            ),
        ),
    )
    monkeypatch.setattr(
        tushare_client,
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

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/stocks/600000/realtime-macd", params={"period": "15min"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "600000"
    assert body["period"] == "15min"
    assert body["realtime_price"] == 10.25
    assert body["realtime_time"].startswith("2026-07-27T09:45:00")
    assert body["macd_points"]
    assert "turning_points" in body


def test_realtime_macd_endpoint_returns_422_when_history_is_short(monkeypatch):
    _disable_scan_recovery(monkeypatch)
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
        "recent_minute_inputs",
        lambda stock, freq, bars, end_date: (_ for _ in ()).throw(
            DataIncompleteError("600000 15min 分钟数据不足：实际 1 根，至少需要 240 根")
        ),
    )

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/api/stocks/600000/realtime-macd", params={"period": "15min"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["detail"] == "600000 15min 分钟数据不足：实际 1 根，至少需要 240 根"
