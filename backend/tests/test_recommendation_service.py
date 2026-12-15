from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.algorithm.recommendation_performance import PerformanceSummary
from app.database import Base
from app.models import ScanResult, ScanRun, Stock, StrategyRun, StrategySignal
from app.services import recommendation


def make_session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return Session(engine)


def add_run(db: Session, trade_date: date, run_id: int) -> ScanRun:
    run = ScanRun(
        id=run_id,
        trade_date=trade_date,
        algorithm_version="100002-v1",
        status="done",
        total=2,
        success_count=2,
    )
    db.add(run)
    return run


def add_scan(
    db: Session,
    run_id: int,
    trade_date: date,
    code: str,
    name: str,
    grade: str,
    *,
    buy: bool = False,
    turning: bool = False,
) -> None:
    db.add(
        ScanResult(
            run_id=run_id,
            stock_code=code,
            stock_name=name,
            market="主板",
            status="scored",
            trade_date=trade_date,
            algorithm_version="100002-v1",
            score=80.0 if grade == "quality" else 60.0,
            grade=grade,
            macd_buy_triggered_today=buy,
            macd_buy_active=buy,
            macd_turning_up=turning,
        )
    )


def add_strategy_run(db: Session, trade_date: date, run_id: int) -> StrategyRun:
    run = StrategyRun(
        id=run_id,
        trade_date=trade_date,
        algorithm_version="100004-v1",
        status="done",
        total=2,
        success_count=2,
    )
    db.add(run)
    return run


def add_signal(
    db: Session,
    run_id: int,
    trade_date: date,
    code: str,
    name: str,
    action: str,
) -> None:
    db.add(
        StrategySignal(
            run_id=run_id,
            stock_code=code,
            stock_name=name,
            market="主板",
            trade_date=trade_date,
            algorithm_version="100004-v1",
            action=action,
            position_delta=0.3 if action in {"open", "add"} else 0,
            position_after=0.3,
            environment_allowed=True,
            details={},
        )
    )


def test_load_event_seeds_deduplicates_and_tags_composite() -> None:
    db = make_session()
    try:
        db.add_all(
            [
                Stock(code="000001", symbol="000001.SZ", name="A", market="主板"),
                Stock(code="000002", symbol="000002.SZ", name="B", market="主板"),
            ]
        )
        day1 = date(2026, 1, 2)
        day2 = date(2026, 1, 5)
        day3 = date(2026, 1, 6)
        add_run(db, day1, 1)
        add_run(db, day2, 2)
        add_run(db, day3, 3)
        add_scan(db, 1, day1, "000001", "A", "quality", buy=True, turning=True)
        add_scan(db, 1, day1, "000002", "B", "quality", buy=True)
        add_scan(db, 2, day2, "000001", "A", "quality", turning=True)
        add_scan(db, 2, day2, "000002", "B", "watch")
        add_scan(db, 3, day3, "000001", "A", "quality")
        add_scan(db, 3, day3, "000002", "B", "quality")
        add_strategy_run(db, day1, 1)
        add_strategy_run(db, day2, 2)
        add_strategy_run(db, day3, 3)
        add_signal(db, 1, day1, "000001", "A", "open")
        add_signal(db, 2, day2, "000002", "B", "add")
        add_signal(db, 3, day3, "000001", "A", "hold")
        db.commit()

        seeds = recommendation.load_event_seeds(db, day1, day3)
        by_key = {
            (item.algorithm, item.signal_type, item.stock_code, item.trade_date): item
            for item in seeds
        }

        # 100002: A first entry on day1, B first entry on day1, B re-entry on day3.
        assert (
            by_key[("100002", "优质", "000001", day1)].event_kind == "首次"
        )
        assert (
            by_key[("100002", "优质", "000002", day1)].event_kind == "首次"
        )
        assert (
            by_key[("100002", "优质", "000002", day3)].event_kind == "重新进入"
        )
        assert ("100002", "优质", "000001", day3) not in by_key

        # 100003: A has a combined signal on day1, B a buy trigger on day1,
        # A a turning point on day2.
        assert ("100003", "双重信号", "000001", day1) in by_key
        assert ("100003", "买入触发", "000002", day1) in by_key
        assert ("100003", "红色拐点", "000001", day2) in by_key
        assert ("100003", "买入触发", "000001", day1) not in by_key

        # 100004: open/add are events; hold is not.
        assert ("100004", "首次建仓", "000001", day1) in by_key
        assert ("100004", "加仓", "000002", day2) in by_key
        assert ("100004", "首次建仓", "000001", day3) not in by_key

        # Composite tag is applied to the two original events, not a third one.
        assert by_key[("100003", "双重信号", "000001", day1)].composite is True
        assert by_key[("100004", "首次建仓", "000001", day1)].composite is True
        assert len(seeds) == 8
    finally:
        db.close()


def test_performance_cache_hits_until_data_version_changes(monkeypatch) -> None:
    recommendation.clear_performance_cache()
    calls = []
    versions = iter(
        [
            ("v1",), ("v1",),  # first call: before + after
            ("v1",),           # second call: cache hit
            ("v2",), ("v2",),  # third call: changed data, recompute
        ]
    )
    monkeypatch.setattr(
        recommendation,
        "_performance_data_version",
        lambda db: next(versions),
    )

    summary = PerformanceSummary(
        groups=(),
        alpha_iid=None,
        alpha_nw=None,
        delta_alpha=None,
        alpha0=0.05,
        min_sample=20,
        events=(),
    )

    def fake_build(*args, **kwargs):
        calls.append(1)
        return summary, [], []

    monkeypatch.setattr(recommendation, "build_performance", fake_build)
    try:
        from datetime import date

        start = date(2026, 1, 1)
        end = date(2026, 1, 31)
        recommendation.build_performance_cached(None, start, end)
        recommendation.build_performance_cached(None, start, end)
        recommendation.build_performance_cached(None, start, end)
        assert len(calls) == 2
    finally:
        recommendation.clear_performance_cache()
