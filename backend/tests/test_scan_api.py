from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base
from app.deps import get_db
from app.main import app
from app.models import ScanResult, ScanRun, StrategyRun, StrategySignal
from app.services.errors import ScanAlreadyRunningError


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


def test_manual_scan_accepts_trade_date_without_token(monkeypatch):
    called = {}

    def fake_enqueue_scan(db, trade_date=None, idempotent_done=False):
        called["trade_date"] = trade_date
        called["idempotent_done"] = idempotent_done
        return ScanRun(
            id=7,
            trade_date=date(2026, 6, 24),
            algorithm_version="100002-v1",
            status="queued",
            total=0,
            success_count=0,
            excluded_count=0,
            failed_count=0,
        )

    def fake_schedule(background_tasks, run_id):
        called["run_id"] = run_id

    monkeypatch.setattr("app.api.scan.scanner.enqueue_scan", fake_enqueue_scan)
    monkeypatch.setattr("app.api.scan._schedule_scan", fake_schedule)
    with TestClient(app) as client:
        response = client.post("/api/scan/manual", json={"trade_date": "2026-06-24"})

    assert response.status_code == 202
    assert called["trade_date"] == date(2026, 6, 24)
    assert called["idempotent_done"] is False
    assert called["run_id"] == 7
    assert response.json()["trade_date"] == "2026-06-24"
    assert response.json()["status"] == "queued"


def test_scan_run_enqueues_async_job(monkeypatch):
    called = {}

    def fake_enqueue_scan(db, trade_date=None, idempotent_done=False):
        called["trade_date"] = trade_date
        called["idempotent_done"] = idempotent_done
        return ScanRun(
            id=11,
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="queued",
            total=0,
            success_count=0,
            excluded_count=0,
            failed_count=0,
        )

    def fake_schedule(background_tasks, run_id):
        called["run_id"] = run_id

    monkeypatch.setattr(settings, "scan_token", "secret")
    monkeypatch.setattr("app.api.scan.scanner.enqueue_scan", fake_enqueue_scan)
    monkeypatch.setattr("app.api.scan._schedule_scan", fake_schedule)
    with TestClient(app) as client:
        response = client.post("/api/scan/run", headers={"X-Scan-Token": "secret"})

    assert response.status_code == 202
    assert called["trade_date"] is None
    assert called["idempotent_done"] is True
    assert called["run_id"] == 11
    assert response.json()["status"] == "queued"


def test_get_scan_run_returns_status():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            id=7,
            trade_date=date(2026, 6, 24),
            algorithm_version="100002-v1",
            status="running",
            total=100,
            success_count=90,
            excluded_count=10,
            failed_count=0,
        )
        db.add(run)
        db.commit()

    app.dependency_overrides[get_db] = _override_db(engine)
    try:
        with TestClient(app) as client:
            response = client.get("/api/scan/runs/7")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 7
    assert body["status"] == "running"


def test_list_scan_runs_includes_unfinished_runs_first():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        queued_run = ScanRun(
            id=9,
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="queued",
            total=0,
            success_count=0,
            excluded_count=0,
            failed_count=0,
            started_at=datetime(2026, 6, 25, 9, 5, tzinfo=timezone.utc),
        )
        done_run = ScanRun(
            id=8,
            trade_date=date(2026, 6, 24),
            algorithm_version="100002-v1",
            status="done",
            total=100,
            success_count=80,
            excluded_count=15,
            failed_count=5,
            started_at=datetime(2026, 6, 24, 15, 0, tzinfo=timezone.utc),
            finished_at=datetime(2026, 6, 24, 15, 20, tzinfo=timezone.utc),
        )
        db.add_all([done_run, queued_run])
        db.commit()

    app.dependency_overrides[get_db] = _override_db(engine)
    try:
        with TestClient(app) as client:
            response = client.get("/api/scan/runs", params={"limit": 10})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body] == [9, 8]
    assert body[0]["status"] == "queued"


def test_cancel_running_scan_marks_failed():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            id=7,
            trade_date=date(2026, 6, 24),
            algorithm_version="100002-v1",
            status="running",
            total=100,
            success_count=90,
            excluded_count=10,
            failed_count=0,
        )
        db.add(run)
        db.commit()

    app.dependency_overrides[get_db] = _override_db(engine)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/scan/runs/7/cancel",
                json={"reason": "手动停止旧任务"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"] == "手动停止旧任务"


def test_cancel_non_running_scan_conflicts():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            id=8,
            trade_date=date(2026, 6, 24),
            algorithm_version="100002-v1",
            status="done",
            total=100,
            success_count=90,
            excluded_count=10,
            failed_count=0,
        )
        db.add(run)
        db.commit()

    app.dependency_overrides[get_db] = _override_db(engine)
    try:
        with TestClient(app) as client:
            response = client.post("/api/scan/runs/8/cancel")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409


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
            macd_buy_triggered_count=1,
            macd_buy_active_count=1,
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
                    macd_buy_triggered_today=False,
                    macd_buy_active=False,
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
                    macd_buy_triggered_today=True,
                    macd_buy_active=True,
                    macd_turning_up=True,
                    macd_buy_recent_trigger_date=date(2026, 6, 25),
                ),
            ]
        )
        strategy_run = StrategyRun(
            trade_date=run.trade_date,
            algorithm_version="100004-v1",
            status="done",
            total=2,
            success_count=2,
            open_count=1,
        )
        db.add(strategy_run)
        db.flush()
        db.add(
            StrategySignal(
                run_id=strategy_run.id,
                stock_code="600519",
                stock_name="贵州茅台",
                market="主板",
                trade_date=run.trade_date,
                algorithm_version="100004-v1",
                action="open",
                environment_allowed=True,
            )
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
    assert body["requested_trade_date"] is None
    assert body["resolved_trade_date"] == "2026-06-25"
    assert body["fallback_applied"] is False
    assert body["run"]["trade_date"] == "2026-06-25"
    assert body["run"]["macd_buy_triggered_count"] == 1
    assert body["run"]["macd_buy_active_count"] == 1
    assert [item["code"] for item in body["results"]] == ["600519", "000001"]
    assert [item["code"] for item in body["macd_buy_results"]] == ["600519"]
    assert [item["code"] for item in body["macd_both_signal_results"]] == ["600519"]
    assert [item["code"] for item in body["macd_both_open_results"]] == ["600519"]


def test_latest_scan_can_filter_by_trade_date(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        old_run = ScanRun(
            trade_date=date(2026, 6, 24),
            algorithm_version="100002-v1",
            status="done",
            total=1,
            success_count=1,
        )
        new_run = ScanRun(
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="done",
            total=1,
            success_count=1,
        )
        db.add_all([old_run, new_run])
        db.flush()
        db.add(
            ScanResult(
                run_id=old_run.id,
                stock_code="000001",
                stock_name="平安银行",
                market="主板",
                status="scored",
                trade_date=old_run.trade_date,
                algorithm_version=old_run.algorithm_version,
                score=80,
                grade="quality",
                trend_score=60,
                momentum_score=70,
                slope=0.1,
            )
        )
        db.commit()

    app.dependency_overrides[get_db] = _override_db(engine)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/scan/latest",
                params={"trade_date": "2026-06-24", "limit": 20},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["requested_trade_date"] == "2026-06-24"
    assert body["resolved_trade_date"] == "2026-06-24"
    assert body["fallback_applied"] is False
    assert body["run"]["trade_date"] == "2026-06-24"
    assert body["results"][0]["code"] == "000001"


def test_latest_scan_falls_back_to_nearest_completed_run_for_non_trade_date(
    monkeypatch,
):
    monkeypatch.setattr("app.api.scan.recover_unfinished_scan_runs", lambda: None)

    def fake_is_trade_date(target):
        return False

    def fake_completed_run_for_date(db, trade_date=None):
        return None

    fallback_run = ScanRun(
        id=9,
        trade_date=date(2026, 6, 27),
        algorithm_version="100002-v1",
        status="done",
        total=1,
        quality_count=1,
        watch_count=0,
        weak_count=0,
        success_count=1,
        excluded_count=0,
        failed_count=0,
        macd_buy_triggered_count=0,
        macd_buy_active_count=0,
        zero_effective=False,
        started_at=datetime(2026, 6, 27, 15, 0, tzinfo=timezone.utc),
        finished_at=datetime(2026, 6, 27, 15, 5, tzinfo=timezone.utc),
    )

    def fake_latest_completed_run_on_or_before(db, trade_date):
        return fallback_run

    monkeypatch.setattr("app.api.scan.scanner.is_trade_date", fake_is_trade_date)
    monkeypatch.setattr(
        "app.api.scan.scanner.completed_run_for_date",
        fake_completed_run_for_date,
    )
    monkeypatch.setattr(
        "app.api.scan.scanner.latest_completed_run_on_or_before",
        fake_latest_completed_run_on_or_before,
    )
    monkeypatch.setattr("app.api.scan.scanner.top_results", lambda db, run_id, limit: [])
    monkeypatch.setattr("app.api.scan.scanner.macd_buy_results", lambda db, run_id, limit: [])

    with TestClient(app) as client:
        response = client.get(
            "/api/scan/latest",
            params={"trade_date": "2026-06-28", "limit": 20},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["requested_trade_date"] == "2026-06-28"
    assert body["resolved_trade_date"] == "2026-06-27"
    assert body["fallback_applied"] is True
    assert body["run"]["trade_date"] == "2026-06-27"


def test_trade_dates_returns_recent_trade_dates(monkeypatch):
    monkeypatch.setattr(
        "app.api.scan.scanner.recent_trade_dates",
        lambda limit: [date(2026, 6, 30), date(2026, 6, 29)][:limit],
    )

    with TestClient(app) as client:
        response = client.get("/api/scan/trade-dates", params={"limit": 2})

    assert response.status_code == 200
    assert response.json() == {"trade_dates": ["2026-06-30", "2026-06-29"]}


def test_latest_scan_returns_503_when_database_is_unavailable(monkeypatch):
    def fake_completed_run_for_date(db, trade_date=None):
        raise OperationalError("select 1", {}, Exception("db down"))

    monkeypatch.setattr(
        "app.api.scan.scanner.completed_run_for_date",
        fake_completed_run_for_date,
    )

    with TestClient(app) as client:
        response = client.get("/api/scan/latest", params={"limit": 20})

    assert response.status_code == 503
    assert response.json()["detail"] == "数据库暂时不可用，请稍后重试"


def test_manual_scan_returns_409_when_already_running(monkeypatch):
    """手工触发遇到正在进行的扫描应返回 409 Conflict。"""
    run = ScanRun(
        id=42,
        trade_date=date(2026, 6, 24),
        algorithm_version="100002-v1",
        status="running",
        total=0,
        success_count=0,
        excluded_count=0,
        failed_count=0,
    )

    def fake_enqueue_scan(db, trade_date=None, idempotent_done=False):
        raise ScanAlreadyRunningError(run)

    monkeypatch.setattr("app.api.scan.scanner.enqueue_scan", fake_enqueue_scan)
    with TestClient(app) as client:
        response = client.post("/api/scan/manual", json={"trade_date": "2026-06-24"})

    assert response.status_code == 409
    assert "正在进行中" in response.json()["detail"]
    assert "run #42" in response.json()["detail"]
