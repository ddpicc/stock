"""Deterministic 100004-v1 daily long-trend strategy.

This module intentionally has no database or data-source dependency.  Its
state is a *strategy simulation state*, never a user's brokerage position.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import math
import statistics
from typing import Literal

from app.algorithm.engine import DailyInput

ALGORITHM_VERSION = "100004-v1"
Action = Literal["open", "add", "hold", "reduce", "close", "unavailable"]


@dataclass(frozen=True)
class StrategyState:
    position: float = 0.0
    average_cost: float | None = None
    cooldown_remaining: tuple[int, int, int] = (0, 0, 0)
    last_buy_dates: tuple[date | None, date | None, date | None] = (None, None, None)
    state_date: date | None = None


@dataclass(frozen=True)
class StrategyResult:
    trade_date: date
    action: Action
    position_delta: float
    position_after: float
    average_cost_after: float | None
    entry_level: int | None
    sell_rule: str | None
    environment_allowed: bool
    details: dict
    state: StrategyState


def evaluate_day(rows: tuple[DailyInput, ...], previous: StrategyState) -> StrategyResult:
    """Evaluate the latest bar and synchronously advance virtual strategy state.

    Virtual fills use the signal day's close solely to maintain a reproducible
    reference cost.  The product must label this as a strategy simulation, not
    a tradable fill price.
    """
    rows = tuple(sorted(rows, key=lambda item: item.trade_date))
    if len(rows) < 33:
        return _unavailable(rows, previous, "至少需要33个交易日的连续OHLCV数据")
    if len({row.trade_date for row in rows}) != len(rows):
        return _unavailable(rows, previous, "交易日重复")
    if any(row.close <= 0 or row.high <= 0 or row.low <= 0 or row.volume < 0 for row in rows):
        return _unavailable(rows, previous, "存在非正价格或非法成交量")

    end = len(rows) - 1
    sigma20 = _sigma20(rows, end)
    n1 = _dynamic_period(sigma20)
    n2, n3 = 2 * n1, 3 * n1
    if end < n3 + 2:
        return _unavailable(rows, previous, "动态均线所需历史数据不足")

    ma1, ma2, ma3 = (_ma(rows, end, n) for n in (n1, n2, n3))
    k1, k2, k3 = (_slope(rows, end, n) for n in (n1, n2, n3))
    acceleration = k1 - _slope(rows, end - 1, n1)
    atr14 = _atr(rows, end)
    close = rows[end].close
    vol20 = sum(row.volume for row in rows[end - 19 : end + 1]) / 20.0
    phi1 = ma1 > ma2 > ma3
    phi2 = k1 > k2 > k3 > 0 and acceleration >= 0.005
    deviation = (close - ma1) / ma1 if ma1 else 0.0
    phi3 = 0 <= deviation <= 2.5 * sigma20
    phi4 = _sign(close - rows[end - 1].close) == _sign(rows[end].volume - rows[end - 1].volume) and rows[end].volume > vol20
    environment_allowed = phi1 and phi2 and phi3 and phi4
    divergence = (ma1 - ma3) / ma3 if ma3 else 0.0

    cooldowns = tuple(max(value - 1, 0) for value in previous.cooldown_remaining)
    sell_rule, sell_fraction = _sell_rule(previous, close, ma1, ma2, atr14)
    action: Action = "hold"
    delta = 0.0
    entry_level: int | None = None
    position = previous.position
    average_cost = previous.average_cost
    last_dates = list(previous.last_buy_dates)

    # A sell has absolute priority over any same-day buy condition.
    if sell_fraction > 0:
        delta = -min(position, position * sell_fraction)
        position = max(0.0, position + delta)
        action = "close" if position <= 1e-12 else "reduce"
        if position <= 1e-12:
            position = 0.0
            average_cost = None
    else:
        entry_level, target_increment = _buy_level(divergence, environment_allowed, cooldowns)
        if entry_level is not None:
            delta = min(target_increment, 1.0 - position)
            if delta > 0:
                previous_value = position * (average_cost or close)
                position += delta
                average_cost = (previous_value + delta * close) / position
                index = entry_level - 1
                cooldown_list = list(cooldowns)
                cooldown_list[index] = 5
                cooldowns = tuple(cooldown_list)
                last_dates[index] = rows[end].trade_date
                action = "open" if previous.position <= 0 else "add"
            else:
                entry_level = None

    state = StrategyState(
        position=round(position, 8),
        average_cost=round(average_cost, 8) if average_cost is not None else None,
        cooldown_remaining=cooldowns,
        last_buy_dates=(last_dates[0], last_dates[1], last_dates[2]),
        state_date=rows[end].trade_date,
    )
    return StrategyResult(
        trade_date=rows[end].trade_date,
        action=action,
        position_delta=round(delta, 8),
        position_after=state.position,
        average_cost_after=state.average_cost,
        entry_level=entry_level,
        sell_rule=sell_rule,
        environment_allowed=environment_allowed,
        details={
            "sigma20": round(sigma20, 8),
            "periods": {"N1": n1, "N2": n2, "N3": n3},
            "moving_averages": {"MA_N1": round(ma1, 6), "MA_N2": round(ma2, 6), "MA_N3": round(ma3, 6)},
            "slope": {"k_N1": round(k1, 8), "k_N2": round(k2, 8), "k_N3": round(k3, 8), "a_N1": round(acceleration, 8)},
            "environment": {"phi1": phi1, "phi2": phi2, "phi3": phi3, "phi4": phi4, "allowed": environment_allowed},
            "divergence": round(divergence, 8),
            "atr14": round(atr14, 8),
            "volume20": round(vol20, 4),
            "simulation": "virtual state only; not a brokerage position or executable fill",
        },
        state=state,
    )


def replay(rows: tuple[DailyInput, ...], initial: StrategyState | None = None) -> list[StrategyResult]:
    """Replay bars chronologically; useful for bootstrap and deterministic tests."""
    state = initial or StrategyState()
    results: list[StrategyResult] = []
    for index in range(33, len(rows) + 1):
        result = evaluate_day(rows[:index], state)
        if result.action != "unavailable":
            state = result.state
        results.append(result)
    return results


def _unavailable(rows: tuple[DailyInput, ...], state: StrategyState, reason: str) -> StrategyResult:
    trade_date = rows[-1].trade_date if rows else date.min
    return StrategyResult(trade_date, "unavailable", 0.0, state.position, state.average_cost, None, None, False, {"reason": reason}, state)


def _sigma20(rows: tuple[DailyInput, ...], end: int) -> float:
    values = [math.log(rows[index].close / rows[index - 1].close) for index in range(end - 20, end)]
    return statistics.stdev(values) if len(values) > 1 else 0.0


def _dynamic_period(sigma20: float) -> int:
    if sigma20 <= 0:
        return 10
    return min(max(math.floor(5 * 0.025 / sigma20 + 0.5), 3), 10)


def _ma(rows: tuple[DailyInput, ...], end: int, period: int) -> float:
    return sum(row.close for row in rows[end - period + 1 : end + 1]) / period


def _slope(rows: tuple[DailyInput, ...], end: int, period: int) -> float:
    today = _ma(rows, end, period)
    yesterday = _ma(rows, end - 1, period)
    return (today - yesterday) / yesterday if yesterday else 0.0


def _atr(rows: tuple[DailyInput, ...], end: int) -> float:
    values = []
    for index in range(end - 13, end + 1):
        current, previous = rows[index], rows[index - 1]
        values.append(max(current.high - current.low, abs(current.high - previous.close), abs(current.low - previous.close)))
    return sum(values) / 14.0


def _sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def _buy_level(divergence: float, environment_allowed: bool, cooldowns: tuple[int, int, int]) -> tuple[int | None, float]:
    if not environment_allowed:
        return None, 0.0
    if 0 < divergence <= 0.04:
        level, increment = 1, 0.4
    elif 0.04 < divergence <= 0.09:
        level, increment = 2, 0.3
    elif divergence > 0.09:
        level, increment = 3, 0.3
    else:
        return None, 0.0
    return (level, increment) if cooldowns[level - 1] == 0 else (None, 0.0)


def _sell_rule(state: StrategyState, close: float, ma1: float, ma2: float, atr: float) -> tuple[str | None, float]:
    if state.position <= 0:
        return None, 0.0
    if ma1 <= ma2:
        return "SL", 1.0
    if close < ma2 - 0.5 * atr:
        return "SS2", 0.7
    if close < ma1 - 0.5 * atr:
        return "SS1", 0.3
    if state.average_cost is not None and close >= state.average_cost + 1.5 * atr:
        return "ST", 1.0
    return None, 0.0
