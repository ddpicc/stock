from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.algorithm.engine import DailyInput
from app.database import Base
from app.models import FactorSnapshot, ScanResult, ScanRun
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


def _rows_ending_at(end: date, count: int = 80) -> tuple[DailyInput, ...]:
    start = end - timedelta(days=count - 1)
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


def test_shared_aligned_rows_apply_forward_adjustment():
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
    rows = scanner.market_data.aligned_rows(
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

        # cron 幂等路径：done 状态直接返回，不重跑
        returned = scanner.run_daily_scan(db, idempotent_done=True)

    assert returned.id == run.id
    assert returned.status == "done"


def test_manual_enqueue_reruns_when_done(monkeypatch):
    """手工触发（idempotent_done=False）遇到 done 的 run 应重置为 queued 重跑。"""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda end_date=None: [trade_date])
    with Session(engine) as db:
        run = ScanRun(
            trade_date=trade_date,
            algorithm_version="100002-v1",
            status="done",
            success_count=10,
            zero_effective=False,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        original_id = run.id

        rerun = scanner.enqueue_scan(db, trade_date)

    assert rerun.id == original_id  # 复用同一行（唯一约束）
    assert rerun.status == "queued"
    assert rerun.success_count == 0
    assert rerun.zero_effective is False


def test_enqueue_rejects_when_running(monkeypatch):
    """当日已有 queued/running 的 run 时，手工触发应抛 ScanAlreadyRunningError。"""
    from app.services.errors import ScanAlreadyRunningError

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda end_date=None: [trade_date])
    with Session(engine) as db:
        run = ScanRun(
            trade_date=trade_date,
            algorithm_version="100002-v1",
            status="running",
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        with pytest.raises(ScanAlreadyRunningError) as exc_info:
            scanner.enqueue_scan(db, trade_date)
        assert exc_info.value.run.id == run.id


def test_run_scan_uses_specified_trade_date(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 24)
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows_ending_at(trade_date, 80),
    )
    monkeypatch.setattr(
        scanner,
        "_scan_trade_dates",
        lambda end_date=None: [date(2026, 6, 23), trade_date],
    )
    monkeypatch.setattr(scanner, "_build_scan_inputs", lambda dates: [bundle])

    with Session(engine) as db:
        run = scanner.run_scan(db, trade_date)

    assert run.status == "done"
    assert run.trade_date == trade_date


def test_enqueue_scan_marks_run_queued(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 24)
    monkeypatch.setattr(
        scanner,
        "_scan_trade_dates",
        lambda end_date=None: [date(2026, 6, 23), trade_date],
    )

    with Session(engine) as db:
        run = scanner.enqueue_scan(db, trade_date)

    assert run.status == "queued"
    assert run.trade_date == trade_date


def test_cancel_run_marks_running_task_failed():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="running",
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        cancelled = scanner.cancel_run(db, run.id, "测试取消")

    assert cancelled.status == "failed"
    assert cancelled.error == "测试取消"
    assert cancelled.finished_at is not None


def test_cancel_run_marks_queued_task_failed():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        run = ScanRun(
            trade_date=date(2026, 6, 25),
            algorithm_version="100002-v1",
            status="queued",
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        cancelled = scanner.cancel_run(db, run.id, "测试取消")

    assert cancelled.status == "failed"
    assert cancelled.error == "测试取消"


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

    scored = scanner._score_bundle(run, bundle)

    assert scored.scan_result.status == "excluded"
    assert "至少需要79日" in (scored.scan_result.exclusion_reason or "")
    assert scored.factor_result is None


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

    scored = scanner._score_bundle(run, bundle)

    assert scored.scan_result.status == "excluded"
    assert "名称含ST" in (scored.scan_result.exclusion_reason or "")
    assert scored.factor_result is None


def test_score_bundle_excludes_when_target_trade_date_is_not_aligned():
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
        rows=_rows_ending_at(date(2026, 6, 24), 80),
    )

    scored = scanner._score_bundle(run, bundle)

    assert scored.scan_result.status == "excluded"
    assert "最新可评分日期为 2026-06-24" in (scored.scan_result.exclusion_reason or "")
    assert scored.factor_result is None


def test_score_bundle_records_macd_buy_signal_fields(monkeypatch):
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
        rows=_rows_ending_at(date(2026, 6, 25), 80),
    )
    monkeypatch.setattr(
        scanner,
        "detect_daily_turning_points",
        lambda rows: SimpleNamespace(
            open_position_summary=SimpleNamespace(
                trade_date=date(2026, 6, 25),
                active=True,
                triggered_today=True,
                recent_window_days=5,
                recent_trigger_date=date(2026, 6, 25),
            ),
            # 扫描交易日当天为一个 DIF 上行拐点（红色 ↑）。
            turning_points=(
                SimpleNamespace(trade_date=date(2026, 6, 25), direction="up"),
            ),
        ),
    )

    scored = scanner._score_bundle(run, bundle)

    assert scored.scan_result.status == "scored"
    assert scored.scan_result.macd_buy_triggered_today is True
    assert scored.scan_result.macd_buy_active is True
    assert scored.scan_result.macd_turning_up is True
    assert scored.scan_result.macd_buy_recent_trigger_date == date(2026, 6, 25)


def test_run_daily_scan_persists_factor_snapshots(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows_ending_at(trade_date, 80),
    )
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda: [trade_date])
    monkeypatch.setattr(scanner, "_build_scan_inputs", lambda dates: [bundle])

    with Session(engine) as db:
        run = scanner.run_daily_scan(db)
        snapshots = db.query(FactorSnapshot).all()
        results = db.query(ScanResult).all()

    assert run.status == "done"
    assert len(results) == 1
    assert results[0].status == "scored"
    assert isinstance(results[0].macd_buy_triggered_today, bool)
    assert isinstance(results[0].macd_buy_active, bool)
    assert isinstance(results[0].macd_turning_up, bool)
    assert len(snapshots) == 1
    assert snapshots[0].stock_code == "600000"
    assert snapshots[0].market_source == "tushare_daily_adj_factor"


def test_execute_scan_releases_transaction_before_bulk_fetch(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows_ending_at(trade_date, 80),
    )
    observed = {}

    def fake_build_scan_inputs(dates):
        observed["in_transaction_before_fetch"] = db.in_transaction()
        return [bundle]

    monkeypatch.setattr(scanner, "_build_scan_inputs", fake_build_scan_inputs)
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda end_date=None: [trade_date])

    with Session(engine) as db:
        run, trade_dates, _ = scanner.start_scan(db, trade_date, queued=True)
        scanner.execute_scan(db, run.id, trade_dates=trade_dates)

    assert observed["in_transaction_before_fetch"] is False


def test_execute_scan_marks_run_failed_when_progress_commit_drops_connection(
    monkeypatch,
):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows_ending_at(trade_date, 80),
    )
    monkeypatch.setattr(scanner, "_build_scan_inputs", lambda dates: [bundle])
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda end_date=None: [trade_date])

    with Session(engine) as db:
        run, trade_dates, _ = scanner.start_scan(db, trade_date, queued=True)
        original_commit = db.commit
        state = {"raised": False}

        def flaky_commit():
            current_run = scanner.get_run(db, run.id)
            if (
                current_run is not None
                and current_run.total > 0
                and not state["raised"]
            ):
                state["raised"] = True
                raise OperationalError(
                    "UPDATE scan_runs SET total = 1",
                    {},
                    Exception("server closed the connection unexpectedly"),
                )
            return original_commit()

        monkeypatch.setattr(db, "commit", flaky_commit)

        returned = scanner.execute_scan(db, run.id, trade_dates=trade_dates)
        refreshed = scanner.get_run(db, run.id)

    assert state["raised"] is True
    assert returned.status == "failed"
    assert refreshed is not None
    assert refreshed.status == "failed"
    assert "server closed the connection unexpectedly" in (refreshed.error or "")


def test_unfinished_runs_lists_queued_and_running():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                ScanRun(
                    trade_date=date(2026, 6, 23),
                    algorithm_version="100002-v1",
                    status="queued",
                ),
                ScanRun(
                    trade_date=date(2026, 6, 24),
                    algorithm_version="100002-v1",
                    status="running",
                ),
                ScanRun(
                    trade_date=date(2026, 6, 25),
                    algorithm_version="100002-v1",
                    status="done",
                ),
            ]
        )
        db.commit()

        runs = scanner.unfinished_runs(db)

    assert [run.status for run in runs] == ["queued", "running"]


def test_execute_scan_marks_zero_effective_when_all_excluded(monkeypatch):
    """全量 excluded（数据未对齐）→ done + zero_effective=True。"""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    # rows 最后一天比 trade_date 早一天 → 触发「未对齐」excluded
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows_ending_at(date(2026, 6, 24), 80),
    )
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda end_date=None: [trade_date])
    monkeypatch.setattr(scanner, "_build_scan_inputs", lambda dates: [bundle])

    with Session(engine) as db:
        run = scanner.run_scan(db, trade_date)

    assert run.status == "done"
    assert run.success_count == 0
    assert run.zero_effective is True


def test_execute_scan_zero_effective_false_when_has_scores(monkeypatch):
    """有评分成功 → done + zero_effective=False。"""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    trade_date = date(2026, 6, 25)
    bundle = scanner.ScanInputBundle(
        stock={
            "code": "600000",
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "market": "主板",
            "list_date": "19991110",
        },
        rows=_rows_ending_at(trade_date, 80),
    )
    monkeypatch.setattr(scanner, "_scan_trade_dates", lambda end_date=None: [trade_date])
    monkeypatch.setattr(scanner, "_build_scan_inputs", lambda dates: [bundle])

    with Session(engine) as db:
        run = scanner.run_scan(db, trade_date)

    assert run.status == "done"
    assert run.success_count == 1
    assert run.zero_effective is False
