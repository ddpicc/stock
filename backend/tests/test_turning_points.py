from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.algorithm.engine import DailyInput
from app.algorithm.turning_points import (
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


def test_invalid_params_raise_clear_errors():
    with pytest.raises(ValueError, match="lambda"):
        detect_daily_turning_points(make_rows([10.0] * 40), lam=0.1)

    with pytest.raises(ValueError, match="weights"):
        detect_daily_turning_points(make_rows([10.0] * 40), weights=(0.4, 0.3, 0.2))
