"""Versioned, data-source-independent scoring contract."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
import statistics
from typing import Any, Literal

from app.config import settings

Grade = Literal["quality", "watch", "weak"]

# 100002-v1 regime thresholds. The user-selected aggressive profile delays
# regime changes until both trend deterioration signals are clear.
REGIME_RISK_PROFILE = "aggressive"
AGGRESSIVE_ADJUSTMENT_MA20_SLOPE = -0.008
AGGRESSIVE_ADJUSTMENT_PRICE_VS_MA20 = -0.05
AGGRESSIVE_UPPER_MA20_SLOPE = 0.008


class AlgorithmNotConfirmedError(RuntimeError):
    """Raised while the clarification document is not approved."""


@dataclass(frozen=True)
class DailyInput:
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    net_amount: float


@dataclass(frozen=True)
class MinuteInput:
    """Intraday OHLCV bar keyed by a full datetime (for realtime minute MACD).

    Mirrors DailyInput but uses a ``trade_time`` timestamp so multiple bars on
    the same trading day stay distinct. ``net_amount`` has no intraday source,
    so it defaults to 0.0.
    """

    trade_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    net_amount: float = 0.0


@dataclass(frozen=True)
class ScoringInput:
    code: str
    symbol: str
    name: str
    listing_date: date | None
    is_st: bool
    rows: tuple[DailyInput, ...]
    market_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AlgorithmResult:
    trade_date: date
    algorithm_version: str
    score: float
    grade: Grade
    trend_score: float
    momentum_score: float
    slope: float
    details: dict[str, Any]
    exclusion_reason: str | None = None


def ensure_algorithm_ready() -> None:
    if not settings.algorithm_confirmed:
        raise AlgorithmNotConfirmedError(
            "算法规范尚未确认：请完成 docs/algorithm-clarifications.md，"
            "并在部署配置中设置 ALGORITHM_CONFIRMED=true"
        )
    if settings.algorithm_version != "100002-v1":
        raise AlgorithmNotConfirmedError(
            f"算法版本 {settings.algorithm_version} 未获确认，当前仅支持 100002-v1"
        )


def score(data: ScoringInput) -> AlgorithmResult:
    """Execute the confirmed 100002-v1 single-stock algorithm."""
    ensure_algorithm_ready()
    rows = tuple(sorted(data.rows, key=lambda row: row.trade_date))
    if len(rows) < 79:
        raise ValueError(f"算法至少需要79个对齐交易日，实际仅{len(rows)}日")
    if len({row.trade_date for row in rows}) != len(rows):
        raise ValueError("输入数据包含重复交易日")
    if any(
        not math.isfinite(value)
        for row in rows
        for value in (
            row.open,
            row.high,
            row.low,
            row.close,
            row.volume,
            row.amount,
            row.net_amount,
        )
    ):
        raise ValueError("输入数据包含非有限数值")

    exclusion_reason = _exclusion_reason(data, rows)
    if exclusion_reason:
        return AlgorithmResult(
            trade_date=rows[-1].trade_date,
            algorithm_version=settings.algorithm_version,
            score=0.0,
            grade="weak",
            trend_score=0.0,
            momentum_score=0.0,
            slope=0.0,
            details={"excluded": True, "reason": exclusion_reason},
            exclusion_reason=exclusion_reason,
        )

    end = len(rows) - 1
    trend_score, trend_detail = compute_trend(rows, end)
    momentum_score, momentum_detail = compute_momentum(rows, end)

    y_values: list[float] = []
    daily_series: list[dict[str, Any]] = []
    for index in range(end - 19, end + 1):
        daily_t, _ = compute_trend(rows, index)
        daily_k, _ = compute_momentum(rows, index)
        combined = (daily_t + daily_k) / 2.0
        y_values.append(combined)
        daily_series.append(
            {
                "trade_date": rows[index].trade_date.isoformat(),
                "T": daily_t,
                "K": daily_k,
                "y": round(combined, 6),
            }
        )
    slope = compute_slope(y_values)
    regime, weights, return_20 = classify_regime(rows, end)
    raw_z = (
        weights["alpha"] * trend_score
        + weights["beta"] * momentum_score
        + weights["gamma"] * (slope * 100.0)
    )
    z = float(_round_score(raw_z))
    grade: Grade = (
        "quality" if z >= 80 else "watch" if z >= 60 else "weak"
    )
    return AlgorithmResult(
        trade_date=rows[-1].trade_date,
        algorithm_version=settings.algorithm_version,
        score=z,
        grade=grade,
        trend_score=trend_score,
        momentum_score=momentum_score,
        slope=round(slope, 8),
        details={
            "S1_trend": trend_detail,
            "S2_momentum": momentum_detail,
            "S3_slope": {
                "M": 20,
                "S": round(slope, 8),
                "daily_combined_values": daily_series,
            },
            "S4_fusion": {
                "regime": regime,
                "return_20": round(return_20, 8),
                "weights": weights,
                "formula": "alpha*T + beta*K + gamma*(S*100)",
                "raw_Z": round(raw_z, 6),
                "Z": z,
            },
            "S5_grade": {"grade": grade},
        },
    )


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _round_score(value: float) -> int:
    """Round non-negative scores half-up after clamping."""
    return math.floor(_clamp(value) + 0.5)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def compute_trend(
    rows: tuple[DailyInput, ...], end: int
) -> tuple[float, dict[str, Any]]:
    closes = [row.close for row in rows]
    current = closes[end]
    ma5 = _mean(closes[end - 4 : end + 1])
    ma20 = _mean(closes[end - 19 : end + 1])
    ma60 = _mean(closes[end - 59 : end + 1])
    if ma5 > ma20 > ma60:
        t0 = 70.0
        state = "bull"
    elif ma5 < ma20 < ma60:
        t0 = 15.0
        state = "bear"
    else:
        t0 = 45.0
        state = "range"

    bias5 = (current - ma5) / ma5 * 100.0 if ma5 else 0.0
    bias20 = (current - ma20) / ma20 * 100.0 if ma20 else 0.0
    bias60 = (current - ma60) / ma60 * 100.0 if ma60 else 0.0
    t1 = 0.4 * bias5 + 0.35 * bias20 + 0.25 * bias60

    sigma_values = [
        statistics.stdev(closes[index - 19 : index + 1])
        for index in range(end - 19, end + 1)
    ]
    sigma20 = sigma_values[-1]
    sigma_max = max(sigma_values)
    lam = 1.0 if sigma_max <= 0 else _clamp(1.0 - sigma20 / sigma_max, 0, 1)
    raw_t = (t0 + t1) * lam
    result = float(_round_score(raw_t))
    return result, {
        "MA5": round(ma5, 6),
        "MA20": round(ma20, 6),
        "MA60": round(ma60, 6),
        "state": state,
        "T0": t0,
        "BIAS5": round(bias5, 6),
        "BIAS20": round(bias20, 6),
        "BIAS60": round(bias60, 6),
        "T1": round(t1, 6),
        "sigma20": round(sigma20, 6),
        "sigma_max_recent_20": round(sigma_max, 6),
        "lambda": round(lam, 8),
        "raw_T": round(raw_t, 6),
        "T": result,
    }


def compute_momentum(
    rows: tuple[DailyInput, ...], end: int
) -> tuple[float, dict[str, Any]]:
    previous = rows[end - 19 : end - 9]
    recent = rows[end - 9 : end + 1]
    previous_volume = _mean([row.volume for row in previous])
    previous_amount = _mean([row.amount for row in previous])
    recent_volume = _mean([row.volume for row in recent])
    recent_amount = _mean([row.amount for row in recent])
    volume_ratio = recent_volume / previous_volume if previous_volume > 0 else 0
    amount_ratio = recent_amount / previous_amount if previous_amount > 0 else 0
    raw_k1 = 50.0 * (volume_ratio + amount_ratio)
    k1 = _clamp(raw_k1)

    positive_returns: list[float] = []
    for index in range(end - 9, end + 1):
        previous_close = rows[index - 1].close
        daily_return = (
            rows[index].close / previous_close - 1.0 if previous_close else 0.0
        )
        positive_returns.append(max(daily_return, 0.0))
    raw_k2 = 100.0 / 10.0 * sum(positive_returns)
    k2 = _clamp(raw_k2)

    net_values = [row.net_amount for row in recent]
    positive_max = max((value for value in net_values if value > 0), default=0.0)
    raw_k3 = (
        100.0 * sum(net_values) / positive_max if positive_max > 0 else 0.0
    )
    k3 = _clamp(raw_k3)

    raw_k = 0.4 * k1 + 0.3 * k2 + 0.3 * k3
    result = float(_round_score(raw_k))
    return result, {
        "K1": round(k1, 6),
        "K1_raw": round(raw_k1, 6),
        "recent_10_volume_mean": round(recent_volume, 6),
        "previous_10_volume_mean": round(previous_volume, 6),
        "recent_10_amount_mean": round(recent_amount, 6),
        "previous_10_amount_mean": round(previous_amount, 6),
        "K2": round(k2, 6),
        "K2_raw": round(raw_k2, 6),
        "positive_decimal_returns": [
            round(value, 8) for value in positive_returns
        ],
        "K3": round(k3, 6),
        "K3_raw": round(raw_k3, 6),
        "net_sum_10": round(sum(net_values), 6),
        "net_max_positive_day_10": round(positive_max, 6),
        "raw_K": round(raw_k, 6),
        "K": result,
    }


def compute_slope(values: list[float]) -> float:
    count = len(values)
    x_values = list(range(1, count + 1))
    sum_x = sum(x_values)
    sum_y = sum(values)
    numerator = count * sum(
        x * y for x, y in zip(x_values, values)
    ) - sum_x * sum_y
    denominator = count * sum(x * x for x in x_values) - sum_x * sum_x
    return numerator / denominator if denominator else 0.0


def classify_regime(
    rows: tuple[DailyInput, ...], end: int
) -> tuple[str, dict[str, float], float]:
    start_close = rows[end - 19].close
    return_20 = rows[end].close / start_close - 1.0 if start_close else 0.0

    # Use the selected risk profile's MA20 thresholds to classify the market
    # regime. The adjustment branch requires both signals so a single noisy
    # pullback does not immediately switch the scoring weights.
    if end >= 20:
        ma20 = _mean([row.close for row in rows[end - 19 : end + 1]])
        previous_ma20 = _mean([row.close for row in rows[end - 20 : end]])
        ma20_slope = (ma20 - previous_ma20) / previous_ma20 if previous_ma20 else 0.0
        price_vs_ma20 = (rows[end].close - ma20) / ma20 if ma20 else 0.0
    else:
        ma20_slope = 0.0
        price_vs_ma20 = 0.0

    if (
        ma20_slope < AGGRESSIVE_ADJUSTMENT_MA20_SLOPE
        and price_vs_ma20 <= AGGRESSIVE_ADJUSTMENT_PRICE_VS_MA20
    ):
        return (
            "structural_adjustment",
            {"alpha": 0.3, "beta": 0.2, "gamma": 0.5},
            return_20,
        )
    if ma20_slope > AGGRESSIVE_UPPER_MA20_SLOPE:
        return "single_side_up", {"alpha": 0.5, "beta": 0.3, "gamma": 0.2}, return_20
    return "range", {"alpha": 0.3, "beta": 0.5, "gamma": 0.2}, return_20


def _exclusion_reason(
    data: ScoringInput, rows: tuple[DailyInput, ...]
) -> str | None:
    if data.is_st or "ST" in data.name.upper():
        return "ST股票，按算法规则剔除"
    if rows[-1].volume <= 0:
        return "最新交易日停牌或无成交量，按算法规则剔除"
    if data.listing_date and rows[0].trade_date <= data.listing_date + timedelta(
        days=10
    ):
        post_listing_returns = [
            rows[index].close / rows[index - 1].close - 1.0
            for index in range(1, len(rows))
            if rows[index - 1].close > 0
        ]
        if post_listing_returns and all(
            daily_return >= 0.095 for daily_return in post_listing_returns
        ):
            return "上市后尚未出现非涨停收盘，按未开板次新股剔除"
    return None
