from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.algorithm.engine import (
    DailyInput,
    ScoringInput,
    classify_regime,
    compute_momentum,
    compute_slope,
    compute_trend,
    score,
)
from app.config import settings


def make_rows(
    count: int = 100,
    daily_return: float = 0.001,
    net_amount: float = 100.0,
) -> tuple[DailyInput, ...]:
    rows = []
    close = 10.0
    start = date(2026, 1, 1)
    for index in range(count):
        close *= 1 + daily_return
        volume = 1000.0 + index * 10
        rows.append(
            DailyInput(
                trade_date=start + timedelta(days=index),
                open=close * 0.99,
                high=close * 1.01,
                low=close * 0.98,
                close=close,
                volume=volume,
                amount=volume * close,
                net_amount=net_amount,
            )
        )
    return tuple(rows)


def test_flat_trend_uses_confirmed_midpoint_and_zero_volatility_rule():
    rows = tuple(
        DailyInput(
            trade_date=date(2026, 1, 1) + timedelta(days=index),
            open=10,
            high=10,
            low=10,
            close=10,
            volume=1000,
            amount=10000,
            net_amount=1,
        )
        for index in range(80)
    )
    trend, detail = compute_trend(rows, 79)
    assert trend == 45
    assert detail["T0"] == 45
    assert detail["lambda"] == 1


def test_momentum_uses_previous_ten_day_baseline_and_positive_daily_net_max():
    rows = list(make_rows(30, daily_return=0))
    for index in range(20, 30):
        row = rows[index]
        rows[index] = DailyInput(
            **{
                **row.__dict__,
                "volume": row.volume * 2,
                "amount": row.amount * 2,
                "net_amount": 10,
            }
        )
    momentum, detail = compute_momentum(tuple(rows), 29)
    assert detail["K1"] == 100
    assert detail["K2"] == 0
    assert detail["K3"] == 100
    assert momentum == 70


def test_slope_and_regime_rules():
    assert compute_slope([float(value) for value in range(1, 21)]) == pytest.approx(1)
    up = make_rows(daily_return=0.004)
    down = make_rows(daily_return=-0.004)
    flat = make_rows(daily_return=0)
    assert classify_regime(up, 99)[0] == "single_side_up"
    assert classify_regime(down, 99)[0] == "structural_adjustment"
    assert classify_regime(flat, 99)[0] == "range"


def test_full_score_returns_versioned_three_class_result(monkeypatch):
    monkeypatch.setattr(settings, "algorithm_confirmed", True)
    monkeypatch.setattr(settings, "algorithm_version", "100002-v1")
    result = score(
        ScoringInput(
            code="600000",
            symbol="600000.SH",
            name="浦发银行",
            listing_date=date(1999, 11, 10),
            is_st=False,
            rows=make_rows(),
        )
    )
    assert 0 <= result.score <= 100
    assert result.grade in {"quality", "watch", "weak"}
    assert result.algorithm_version == "100002-v1"
    assert set(result.details) == {
        "S1_trend",
        "S2_momentum",
        "S3_slope",
        "S4_fusion",
        "S5_grade",
    }


def test_st_stock_is_returned_as_excluded_weak_result(monkeypatch):
    monkeypatch.setattr(settings, "algorithm_confirmed", True)
    monkeypatch.setattr(settings, "algorithm_version", "100002-v1")
    result = score(
        ScoringInput(
            code="600000",
            symbol="600000.SH",
            name="ST示例",
            listing_date=None,
            is_st=True,
            rows=make_rows(),
        )
    )
    assert result.grade == "weak"
    assert result.score == 0
    assert "ST股票" in (result.exclusion_reason or "")
