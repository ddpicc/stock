from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.algorithm.engine import DailyInput
from app.algorithm.turning_points import (
    build_open_position_signals,
    compute_macd,
    detect_daily_turning_points,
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
