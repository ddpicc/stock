"""Daily MACD second-difference turning point detector."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import Literal, Sequence

from app.algorithm.engine import DailyInput

Direction = Literal["up", "down"]


@dataclass(frozen=True)
class MacdPoint:
    trade_date: date
    dif: float
    dea: float
    v_dif: float
    a_dif: float


@dataclass(frozen=True)
class TurningPoint:
    trade_date: date
    direction: Direction
    confidence: float
    v_dif: float
    a_dif: float
    dif: float
    dea: float
    threshold: float


@dataclass(frozen=True)
class TurningPointResult:
    macd_points: tuple[MacdPoint, ...]
    turning_points: tuple[TurningPoint, ...]


def detect_daily_turning_points(
    rows: Sequence[DailyInput],
    *,
    lam: float = 0.5,
    n: int = 20,
    weights: tuple[float, float, float] = (0.40, 0.35, 0.25),
    c_th: float = 0.55,
) -> TurningPointResult:
    """Detect daily turning points from ascending daily price rows.

    Implements docs/100003-拐点检测算法.md with daily defaults.
    """
    _validate_params(lam, n, weights, c_th)
    ordered = tuple(sorted(rows, key=lambda row: row.trade_date))
    if len(ordered) != len({row.trade_date for row in ordered}):
        raise ValueError("拐点算法输入数据包含重复交易日")
    for row in ordered:
        if not math.isfinite(row.close) or row.close <= 0:
            raise ValueError("拐点算法要求收盘价为有限正数")

    closes = [row.close for row in ordered]
    if not closes:
        return TurningPointResult(macd_points=(), turning_points=())

    dif, dea = compute_macd(closes)
    v_dif = _diff(dif)
    v_dea = _diff(dea)
    a_dif = _diff(v_dif)
    a_dea = _diff(v_dea)

    macd_points = tuple(
        MacdPoint(
            trade_date=row.trade_date,
            dif=dif[index],
            dea=dea[index],
            v_dif=v_dif[index],
            a_dif=a_dif[index],
        )
        for index, row in enumerate(ordered)
    )

    if len(ordered) < n + 3:
        return TurningPointResult(
            macd_points=macd_points,
            turning_points=(),
        )

    w1, w2, w3 = weights
    turning_points: list[TurningPoint] = []
    for t in range(n + 2, len(ordered)):
        sigma_a = _std(a_dif[t - n : t])
        sigma_v = _std(v_dif[t - n : t])
        if sigma_a <= 0 or sigma_v <= 0:
            continue

        theta = lam * sigma_a
        direction = turning_candidate(t, v_dif, a_dif, theta)
        if direction is None:
            continue

        jump_a = abs(a_dif[t] - a_dif[t - 1])
        jump_v = abs(v_dif[t] - v_dif[t - 1])
        eta = 1.0 if a_dea[t] * a_dif[t] > 0 else 0.0
        confidence = (
            w1 * _norm(jump_a / sigma_a)
            + w2 * _norm(jump_v / sigma_v)
            + w3 * eta
        )
        if confidence > c_th:
            turning_points.append(
                TurningPoint(
                    trade_date=ordered[t].trade_date,
                    direction=direction,
                    confidence=confidence,
                    v_dif=v_dif[t],
                    a_dif=a_dif[t],
                    dif=dif[t],
                    dea=dea[t],
                    threshold=theta,
                )
            )

    return TurningPointResult(
        macd_points=macd_points,
        turning_points=tuple(turning_points),
    )


def compute_macd(closes: Sequence[float]) -> tuple[list[float], list[float]]:
    """Return DIF and DEA for close prices using EMA(12), EMA(26), EMA(9)."""
    values = [float(value) for value in closes]
    if not values:
        return [], []
    ema12 = _ema(values, 12)
    ema26 = _ema(values, 26)
    dif = [fast - slow for fast, slow in zip(ema12, ema26, strict=True)]
    dea = _ema(dif, 9)
    return dif, dea


def turning_candidate(
    t: int, v_dif: Sequence[float], a_dif: Sequence[float], theta: float
) -> Direction | None:
    """Return S4 candidate direction for index t, or None."""
    jump_a = abs(a_dif[t] - a_dif[t - 1])
    down = (
        a_dif[t - 1] > 0
        and a_dif[t] < 0
        and v_dif[t] < v_dif[t - 1]
        and v_dif[t - 1] >= v_dif[t - 2]
        and jump_a > theta
    )
    if down:
        return "down"

    up = (
        a_dif[t - 1] < 0
        and a_dif[t] > 0
        and v_dif[t] > v_dif[t - 1]
        and v_dif[t - 1] <= v_dif[t - 2]
        and jump_a > theta
    )
    if up:
        return "up"
    return None


def _validate_params(
    lam: float, n: int, weights: tuple[float, float, float], c_th: float
) -> None:
    w1, w2, w3 = weights
    if not 0.3 <= lam <= 0.8:
        raise ValueError("lambda must be in [0.3, 0.8]")
    if not 12 <= n <= 30:
        raise ValueError("N must be in [12, 30]")
    if not 0.50 <= c_th <= 0.70:
        raise ValueError("C_th must be in [0.50, 0.70]")
    if not 0.30 <= w1 <= 0.50:
        raise ValueError("w1 must be in [0.30, 0.50]")
    if not 0.25 <= w2 <= 0.45:
        raise ValueError("w2 must be in [0.25, 0.45]")
    if not 0.15 <= w3 <= 0.35:
        raise ValueError("w3 must be in [0.15, 0.35]")
    if abs(w1 + w2 + w3 - 1.0) > 1e-9:
        raise ValueError("weights must sum to 1")


def _ema(values: Sequence[float], span: int) -> list[float]:
    alpha = 2.0 / (span + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1.0 - alpha) * out[-1])
    return out


def _diff(values: Sequence[float]) -> list[float]:
    if not values:
        return []
    out = [0.0]
    for index in range(1, len(values)):
        out.append(values[index] - values[index - 1])
    return out


def _std(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))


def _norm(value: float) -> float:
    return value / (1.0 + value)
