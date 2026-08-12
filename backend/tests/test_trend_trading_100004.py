from __future__ import annotations

from datetime import date, timedelta

from app.algorithm.engine import DailyInput
from app.algorithm import trend_trading_100004 as strategy


def _rows(count: int = 70, last_close: float | None = None) -> tuple[DailyInput, ...]:
    start = date(2026, 1, 1)
    values = [10 + index * 0.12 for index in range(count)]
    if last_close is not None:
        values[-1] = last_close
    return tuple(
        DailyInput(
            trade_date=start + timedelta(days=index),
            open=value,
            high=value + 0.3,
            low=value - 0.3,
            close=value,
            volume=1000 + index * 10,
            amount=10000 + index * 100,
            net_amount=0,
        )
        for index, value in enumerate(values)
    )


def test_dynamic_period_is_bounded_and_handles_zero_volatility():
    assert strategy._dynamic_period(0) == 10
    assert strategy._dynamic_period(0.5) == 3
    assert strategy._dynamic_period(0.02) == 6


def test_buy_levels_have_documented_ranges_and_cooldowns():
    assert strategy._buy_level(0.02, True, (0, 0, 0)) == (1, 0.4)
    assert strategy._buy_level(0.05, True, (0, 0, 0)) == (2, 0.3)
    assert strategy._buy_level(0.12, True, (0, 0, 0)) == (3, 0.3)
    assert strategy._buy_level(0.02, True, (5, 0, 0)) == (None, 0.0)
    assert strategy._buy_level(0.02, False, (0, 0, 0)) == (None, 0.0)


def test_sell_priority_closes_existing_position_before_any_buy(monkeypatch):
    rows = _rows(last_close=1)
    previous = strategy.StrategyState(position=0.4, average_cost=10)
    result = strategy.evaluate_day(rows, previous)

    assert result.action == "close"
    assert result.sell_rule == "SL"
    assert result.position_after == 0
    assert result.average_cost_after is None


def test_replay_is_deterministic():
    rows = _rows()
    first = strategy.replay(rows)
    second = strategy.replay(rows)

    assert first == second
    assert first[-1].trade_date == rows[-1].trade_date
