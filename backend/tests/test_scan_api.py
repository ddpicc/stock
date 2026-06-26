from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base
from app.deps import get_db
from app.main import app
from app.models import ScanResult, ScanRun


def _override_db(engine):
    def override():
        with Session(engine) as db:
            yield db

    return override


def test_scan_run_requires_token(monkeypatch):
    monkeypatch.setattr(settings, "scan_token", "secret")
    with TestClient(app) as client:
        response = client.post("/api/scan/run")

    assert response.status_code == 403


def test_latest_scan_returns_top_results(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="done",
            total=2,
            success_count=2,
        )
        db.add(run)
        db.flush()
        db.add_all(
            [
                ScanResult(
                    run_id=run.id,
                    stock_code="000001",
                    stock_name="平安银行",
                    market="主板",
                    status="scored",
                    trade_date=run.trade_date,
                    algorithm_version=run.algorithm_version,
                    score=70,
                    grade="watch",
                    trend_score=60,
                    momentum_score=70,
                    slope=0.1,
                ),
                ScanResult(
                    run_id=run.id,
                    stock_code="600519",
                    stock_name="贵州茅台",
                    market="主板",
                    status="scored",
                    trade_date=run.trade_date,
                    algorithm_version=run.algorithm_version,
                    score=90,
                    grade="quality",
                    trend_score=80,
                    momentum_score=90,
                    slope=0.2,
                ),
            ]
        )
        db.commit()

    app.dependency_overrides[get_db] = _override_db(engine)
    try:
        with TestClient(app) as client:
            response = client.get("/api/scan/latest", params={"limit": 20})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["run"]["trade_date"] == "2026-06-25"
    assert [item["code"] for item in body["results"]] == ["600519", "000001"]
