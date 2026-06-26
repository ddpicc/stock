from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.algorithm.engine import DailyInput
from app.database import Base
from app.models import ScanResult, ScanRun
from app.services import scanner


def _rows(count: int = 80) -> tuple[DailyInput, ...]:
    start = date(2026, 1, 1)
    return tuple(
        DailyInput(
            trade_date=start + timedelta(days=index),
            open=10 + index,
            high=11 + index,
            low=9 + index,
            close=10.5 + index,
            volume=1000 + index,
            amount=10000 + index,
            net_amount=100,
        )
        for index in range(count)
    )


def test_aligned_rows_apply_forward_adjustment():
    trade_dates = [date(2026, 1, 1), date(2026, 1, 2)]
    daily = {
        trade_dates[0]: {
            "open": 10,
            "high": 11,
            "low": 9,
            "close": 10,
            "volume": 100,
            "amount": 1000,
        },
        trade_dates[1]: {
            "open": 20,
            "high": 22,
            "low": 18,
            "close": 20,
            "volume": 200,
            "amount": 4000,
        },
    }
    rows = scanner._aligned_rows(
        trade_dates,
        daily,
        {trade_dates[0]: 2.0, trade_dates[1]: 4.0},
        {trade_dates[0]: 10.0, trade_dates[1]: 20.0},
        latest_adj=4.0,
    )

    assert rows[0].close == 5
    assert rows[1].close == 20
    assert rows[1].net_amount == 20


def test_run_daily_scan_returns_existing_done_run(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="done",
        )
        db.add(run)
        db.commit()
        monkeypatch.setattr(scanner, "_scan_trade_dates", lambda: [date(2026, 6, 25)])

        returned = scanner.run_daily_scan(db)

    assert returned.id == run.id
    assert returned.status == "done"


def test_latest_top_results_are_sorted_by_score():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="done",
        )
        db.add(run)
        db.flush()
        db.add_all(
            [
                ScanResult(
                    run_id=run.id,
                    stock_code="000001",
                    stock_name="低分",
                    market="主板",
                    status="scored",
                    trade_date=run.trade_date,
                    algorithm_version=run.algorithm_version,
                    score=61,
                    grade="watch",
                    trend_score=1,
                    momentum_score=1,
                    slope=0,
                ),
                ScanResult(
                    run_id=run.id,
                    stock_code="600000",
                    stock_name="高分",
                    market="主板",
                    status="scored",
                    trade_date=run.trade_date,
                    algorithm_version=run.algorithm_version,
                    score=88,
                    grade="quality",
                    trend_score=1,
                    momentum_score=1,
                    slope=0,
                ),
            ]
        )
        db.commit()

        rows = scanner.top_results(db, run.id, 20)

    assert [row.stock_code for row in rows] == ["600000", "000001"]


def test_score_bundle_records_data_incomplete_as_excluded():
    run = ScanRun(
        id=1,
        trade_date=date(2026, 6, 25),
        algorithm_version="100002-v1",
    )
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows(20),
    )

    result = scanner._score_bundle(run, bundle)

    assert result.status == "excluded"
    assert "至少需要79日" in (result.exclusion_reason or "")


def test_score_bundle_records_st_name_as_excluded():
    run = ScanRun(
        id=1,
        trade_date=date(2026, 6, 25),
        algorithm_version="100002-v1",
    )
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "ST示例",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows(80),
    )

    result = scanner._score_bundle(run, bundle)

    assert result.status == "excluded"
    assert "名称含ST" in (result.exclusion_reason or "")
