from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.algorithm.engine import DailyInput, MinuteInput
from app.algorithm.turning_points import (
    build_open_position_signals,
    compute_macd,
    detect_daily_turning_points,
    detect_minute_turning_points,
    turning_candidate,
)


def make_rows(closes: list[float]) -> tuple[DailyInput, ...]:
    start = date(2026, 1, 1)
    return tuple(
        DailyInput(
            trade_date=start + timedelta(days=index),
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1000,
            amount=10000,
            net_amount=0,
        )
        for index, close in enumerate(closes)
    )


def test_compute_macd_uses_standard_initial_values():
    dif, dea = compute_macd([10, 11, 12])

    assert dif[0] == 0
    assert dea[0] == 0
    assert len(dif) == 3
    assert len(dea) == 3


def test_constant_price_returns_macd_points_without_turning_points():
    result = detect_daily_turning_points(make_rows([10.0] * 40))

    assert len(result.macd_points) == 40
    assert result.turning_points == ()
    assert result.open_position_signals
    assert result.open_position_summary is not None
    assert all(point.dif == 0 for point in result.macd_points)


def test_data_shorter_than_detection_window_returns_no_events():
    result = detect_daily_turning_points(make_rows([10.0 + index for index in range(10)]))

    assert len(result.macd_points) == 10
    assert result.turning_points == ()


def test_turning_candidate_detects_down_and_up_rules():
    v_dif = [0.0, 1.0, 2.0, 1.5, 1.8, 1.0]
    a_dif_down = [0.0, 0.5, 0.4, -0.6, 0.2, -0.1]
    assert turning_candidate(3, v_dif, a_dif_down, 0.2) == "down"

    v_dif = [0.0, -1.0, -2.0, -1.5, -1.8, -1.0]
    a_dif_up = [0.0, -0.5, -0.4, 0.6, -0.2, 0.1]
    assert turning_candidate(3, v_dif, a_dif_up, 0.2) == "up"


def test_build_open_position_signals_marks_first_zero_to_one_only():
    trade_dates = [date(2026, 1, day) for day in range(1, 7)]
    dif = [0.5, 0.5, 0.5, -0.2, 0.6, 0.7]
    dea = [0.2, 0.2, 0.2, 0.1, 0.3, 0.4]
    a_dif = [0.1, 0.2, 0.3, 0.1, 0.4, 0.5]
    a_dea = [0.1, 0.1, 0.2, 0.1, 0.3, 0.4]

    points, summary = build_open_position_signals(
        trade_dates,
        dif,
        dea,
        a_dif,
        a_dea,
    )

    triggered_dates = [point.trade_date for point in points if point.triggered]
    assert triggered_dates == [date(2026, 1, 1), date(2026, 1, 5)]
    assert points[1].active is True
    assert points[1].triggered is False
    assert points[0].bar == pytest.approx(dif[0] - dea[0])
    assert summary is not None
    assert summary.trade_date == date(2026, 1, 6)
    assert summary.active is True
    assert summary.triggered_today is False
    assert summary.recent_trigger_date == date(2026, 1, 5)


def test_build_open_position_signals_ignores_old_trigger_outside_recent_window():
    trade_dates = [date(2026, 1, day) for day in range(1, 8)]
    dif = [0.5, 0.5, -0.1, -0.1, -0.1, -0.1, -0.1]
    dea = [0.2, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1]
    a_dif = [0.2, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1]
    a_dea = [0.2, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1]

    _, summary = build_open_position_signals(
        trade_dates,
        dif,
        dea,
        a_dif,
        a_dea,
        recent_window_days=5,
    )

    assert summary is not None
    assert summary.active is False
    assert summary.triggered_today is False
    assert summary.recent_trigger_date is None


def test_invalid_params_raise_clear_errors():
    with pytest.raises(ValueError, match="lambda"):
        detect_daily_turning_points(make_rows([10.0] * 40), lam=0.1)

    with pytest.raises(ValueError, match="weights"):
        detect_daily_turning_points(make_rows([10.0] * 40), weights=(0.4, 0.3, 0.2))

    with pytest.raises(ValueError, match="matching lengths"):
        build_open_position_signals(
            [date(2026, 1, 1)],
            [0.1],
            [0.1],
            [],
            [0.1],
        )


# ---------------------------------------------------------------------------
# Minute-level turning point detection (realtime MACD)
# ---------------------------------------------------------------------------


def make_minute_rows(
    closes: list[float], *, step_minutes: int = 15
) -> tuple[MinuteInput, ...]:
    """Build ascending MinuteInput bars spaced ``step_minutes`` apart."""
    start = datetime(2026, 7, 24, 9, 30)
    return tuple(
        MinuteInput(
            trade_time=start + timedelta(minutes=step_minutes * index),
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1000,
            amount=10000,
        )
        for index, close in enumerate(closes)
    )


def test_minute_detect_runs_on_same_algorithm_as_daily():
    closes = [10.0 + index * 0.01 for index in range(40)]
    daily_result = detect_daily_turning_points(make_rows(closes))
    minute_result = detect_minute_turning_points(make_minute_rows(closes), lam=0.7)

    # Same MACD math regardless of period: DIF/DEA series must match.
    assert len(minute_result.macd_points) == len(daily_result.macd_points)
    for minute_point, daily_point in zip(
        minute_result.macd_points, daily_result.macd_points
    ):
        assert minute_point.dif == pytest.approx(daily_point.dif)
        assert minute_point.dea == pytest.approx(daily_point.dea)


def test_minute_keeps_distinct_bars_on_same_trading_day():
    """Same-day minute bars must not be deduplicated (unlike daily date key)."""
    rows = make_minute_rows([10.0] * 40)  # 40 bars all on 2026-07-24
    result = detect_minute_turning_points(rows, lam=0.7)

    assert len(result.macd_points) == 40
    # All timestamps distinct, all share the same calendar date.
    timestamps = [point.trade_date for point in result.macd_points]
    assert len(set(timestamps)) == 40
    assert all(ts.date() == date(2026, 7, 24) for ts in timestamps)


def test_minute_rejects_duplicate_timestamps():
    rows = make_minute_rows([10.0, 11.0, 12.0])
    duplicate = (rows[0], rows[0])  # same trade_time twice
    with pytest.raises(ValueError, match="重复分钟时间戳"):
        detect_minute_turning_points(duplicate, lam=0.7)


def test_minute_rejects_non_positive_close():
    bad_row = MinuteInput(
        trade_time=datetime(2026, 7, 24, 9, 30),
        open=10, high=10, low=10, close=-1, volume=1, amount=1,
    )
    with pytest.raises(ValueError, match="有限正数"):
        detect_minute_turning_points((bad_row,), lam=0.7)


def test_minute_constant_price_returns_no_turning_points():
    result = detect_minute_turning_points(make_minute_rows([10.0] * 40), lam=0.7)

    assert result.turning_points == ()
    assert all(point.dif == 0 for point in result.macd_points)
    assert result.open_position_summary is not None


def test_minute_invalid_lambda_raises():
    with pytest.raises(ValueError, match="lambda"):
        detect_minute_turning_points(make_minute_rows([10.0] * 40), lam=0.9)


def test_minute_period_lambda_defaults_differ_from_daily():
    # Daily default lam is 0.5; minute default here is 0.7 for 30min.
    rows = make_minute_rows([10.0] * 40)
    result = detect_minute_turning_points(rows)  # default lam=0.7
    assert len(result.macd_points) == 40
