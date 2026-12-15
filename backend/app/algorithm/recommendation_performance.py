"""Recommendation-event performance statistics.

Pure, data-source-independent implementation of the recommendation
performance contract:

- fixed-horizon returns measured from the next-trading-day open;
- invalid windows for suspension / missing prices, pending windows for
  right-censored events;
- overlap-adjusted Newey-West variance and t/p values;
- win rate, profit/loss ratio and alpha* comparison.

The module never touches the database or Tushare.  Callers provide an ordered
trading calendar, per-date OHLCV rows and the recommendation event.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import math
from typing import Iterable, Literal, Sequence

Status = Literal["valid", "pending", "invalid"]

DEFAULT_WINDOWS: tuple[int, ...] = (2, 3, 5, 10, 15, 20, 30, 60)
MIN_SAMPLE = 20
DEFAULT_ALPHA = 0.05


@dataclass(frozen=True)
class PriceBar:
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class RecommendationEvent:
    event_id: str
    algorithm: str
    signal_type: str
    stock_code: str
    stock_name: str
    trade_date: date
    entry_date: date
    entry_price: float
    entry_price_raw: float | None = None
    event_kind: str = ""
    composite: bool = False


@dataclass(frozen=True)
class WindowReturn:
    window: int
    end_date: date | None
    end_price: float | None
    return_value: float | None
    status: Status
    reason: str | None = None


@dataclass(frozen=True)
class EventPerformance:
    event: RecommendationEvent
    windows: dict[int, WindowReturn]


@dataclass(frozen=True)
class GroupStats:
    algorithm: str
    signal_type: str
    window: int
    n: int
    mean_return: float | None
    win_rate: float | None
    profit_loss_ratio: float | None
    lag: int
    omega: float | None
    t_stat: float | None
    p_value: float | None
    t_stat_iid: float | None
    p_value_iid: float | None
    significant: bool
    sample_sufficient: bool


@dataclass(frozen=True)
class PerformanceSummary:
    groups: tuple[GroupStats, ...]
    alpha_iid: float | None
    alpha_nw: float | None
    delta_alpha: float | None
    alpha0: float
    min_sample: int
    events: tuple[EventPerformance, ...] = field(default_factory=tuple)


def normal_cdf(value: float) -> float:
    """Standard normal CDF using erf (no scipy dependency)."""
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def two_sided_p(t_stat: float) -> float:
    return 2.0 * (1.0 - normal_cdf(abs(t_stat)))


def evaluate_event(
    event: RecommendationEvent,
    trading_dates: Sequence[date],
    bars: dict[date, PriceBar],
    windows: Sequence[int] = DEFAULT_WINDOWS,
) -> EventPerformance:
    """Evaluate one event over every configured window.

    ``bars`` is keyed by trade date and must use one consistent adjustment
    basis.  The entry price is supplied by the caller (next-day open after
    adjustment).  A window is invalid when any trading day from entry through
    the window end is missing or has zero volume; it is pending when the end
    date lies beyond the latest calendar date.
    """
    ordered_dates = list(trading_dates)
    index_by_date = {item: index for index, item in enumerate(ordered_dates)}
    entry_index = index_by_date.get(event.entry_date)
    entry_bar = bars.get(event.entry_date)
    if entry_index is None or entry_bar is None or entry_bar.volume <= 0:
        return EventPerformance(
            event=event,
            windows={
                window: WindowReturn(
                    window=window,
                    end_date=None,
                    end_price=None,
                    return_value=None,
                    status="invalid",
                    reason="入场日无有效行情",
                )
                for window in windows
            },
        )

    results: dict[int, WindowReturn] = {}
    last_index = len(ordered_dates) - 1
    for window in windows:
        end_index = entry_index + window
        if end_index > last_index:
            results[window] = WindowReturn(
                window=window,
                end_date=None,
                end_price=None,
                return_value=None,
                status="pending",
                reason="窗口未到期",
            )
            continue

        missing = [
            ordered_dates[index]
            for index in range(entry_index, end_index + 1)
            if ordered_dates[index] not in bars
            or bars[ordered_dates[index]].volume <= 0
        ]
        if missing:
            results[window] = WindowReturn(
                window=window,
                end_date=ordered_dates[end_index],
                end_price=None,
                return_value=None,
                status="invalid",
                reason=f"窗口内无有效行情：{missing[0].isoformat()}",
            )
            continue

        end_bar = bars[ordered_dates[end_index]]
        value = end_bar.close / event.entry_price - 1.0
        results[window] = WindowReturn(
            window=window,
            end_date=ordered_dates[end_index],
            end_price=end_bar.close,
            return_value=value,
            status="valid",
        )
    return EventPerformance(event=event, windows=results)


def overlap_ratio(index_i: int, index_j: int, window: int) -> float:
    """Overlap of two half-open windows ``[entry, entry+N)`` on a day axis."""
    if window <= 0:
        return 0.0
    distance = abs(index_i - index_j)
    return max(0.0, 1.0 - distance / window)


def adaptive_lag(entry_indices: Sequence[int], window: int) -> int:
    """Median overlap over candidate pairs, mapped to a Bartlett lag.

    Only pairs with ``|i-j| < N`` are candidates.  When there are no candidate
    pairs, the lag is 1.  The caller caps the result at ``n-1``.

    Distances are counted in a small histogram instead of materialising every
    overlap value; with tens of thousands of events and six windows this keeps
    the statistics page responsive.
    """
    if window <= 0:
        return 1
    # Many recommendations share an entry day.  Aggregating by day turns the
    # pair-distance histogram from O(events * neighbours) into
    # O(unique_days * window), which matters for the daily turning-point list.
    day_counts: dict[int, int] = {}
    for index in entry_indices:
        day_counts[index] = day_counts.get(index, 0) + 1
    days = sorted(day_counts)
    counts = [0] * window
    total = 0
    for count in day_counts.values():
        same_day_pairs = count * (count - 1) // 2
        counts[0] += same_day_pairs
        total += same_day_pairs
    for distance in range(1, window):
        pairs = sum(
            day_counts[day] * day_counts.get(day + distance, 0)
            for day in days
        )
        counts[distance] = pairs
        total += pairs
    if total == 0:
        return 1

    def kth_distance(position: int) -> int:
        seen = 0
        for distance, count in enumerate(counts):
            seen += count
            if seen > position:
                return distance
        return window - 1

    if total % 2:
        median_distance = float(kth_distance(total // 2))
    else:
        median_distance = (
            kth_distance(total // 2 - 1) + kth_distance(total // 2)
        ) / 2.0
    median_overlap = max(0.0, 1.0 - median_distance / window)
    return max(1, math.ceil(median_overlap * window))


def newey_west(
    returns: Sequence[float], lag: int
) -> tuple[float | None, float | None, float | None]:
    """Return ``(omega, t_stat, p_value)`` for the sample mean.

    The input must be sorted by entry date.  ``omega`` is the long-run
    variance of the mean numerator; the variance of the mean is omega / n.
    """
    values = list(returns)
    count = len(values)
    if count < 2:
        return None, None, None
    mean = sum(values) / count
    lag = max(0, min(lag, count - 1))

    def gamma(order: int) -> float:
        if order == 0:
            return sum((value - mean) ** 2 for value in values) / count
        total = sum(
            (values[index] - mean) * (values[index + order] - mean)
            for index in range(count - order)
        )
        return total / count

    omega = gamma(0)
    for order in range(1, lag + 1):
        weight = 1.0 - order / (lag + 1)
        omega += 2.0 * weight * gamma(order)
    if omega <= 0:
        return omega, None, None
    t_stat = mean / math.sqrt(omega / count)
    return omega, t_stat, two_sided_p(t_stat)


def iid_variance(returns: Sequence[float]) -> tuple[float | None, float | None, float | None]:
    """Return ``(omega_iid, t_stat, p_value)`` using gamma(0) only."""
    values = list(returns)
    count = len(values)
    if count < 2:
        return None, None, None
    mean = sum(values) / count
    omega = sum((value - mean) ** 2 for value in values) / count
    if omega <= 0:
        return omega, None, None
    t_stat = mean / math.sqrt(omega / count)
    return omega, t_stat, two_sided_p(t_stat)


def summarize_group(
    performances: Iterable[EventPerformance],
    algorithm: str,
    signal_type: str,
    window: int,
    *,
    entry_index_by_event: dict[str, int] | None = None,
    min_sample: int = MIN_SAMPLE,
    alpha: float = DEFAULT_ALPHA,
) -> GroupStats:
    rows = [
        item
        for item in performances
        if item.event.algorithm == algorithm
        and item.event.signal_type == signal_type
        and item.windows[window].status == "valid"
    ]
    rows.sort(key=lambda item: (item.event.entry_date, item.event.event_id))
    returns = [item.windows[window].return_value for item in rows]
    values = [float(value) for value in returns if value is not None]
    count = len(values)

    if count == 0:
        return GroupStats(
            algorithm=algorithm,
            signal_type=signal_type,
            window=window,
            n=0,
            mean_return=None,
            win_rate=None,
            profit_loss_ratio=None,
            lag=0,
            omega=None,
            t_stat=None,
            p_value=None,
            t_stat_iid=None,
            p_value_iid=None,
            significant=False,
            sample_sufficient=False,
        )

    mean = sum(values) / count
    wins = [value for value in values if value > 0]
    losses = [value for value in values if value < 0]
    win_rate = len(wins) / count
    profit_loss_ratio = (
        (sum(wins) / len(wins)) / abs(sum(losses) / len(losses))
        if wins and losses
        else None
    )

    if entry_index_by_event:
        indices = [
            entry_index_by_event[item.event.event_id]
            for item in rows
            if item.event.event_id in entry_index_by_event
        ]
    else:
        # Fall back to ordinal position; callers should provide real calendar
        # indices whenever possible.
        indices = list(range(count))
    lag = max(1, min(adaptive_lag(indices, window), count - 1))
    omega, t_stat, p_value = newey_west(values, lag)
    _, t_iid, p_iid = iid_variance(values)
    sample_sufficient = count >= min_sample
    return GroupStats(
        algorithm=algorithm,
        signal_type=signal_type,
        window=window,
        n=count,
        mean_return=mean,
        win_rate=win_rate,
        profit_loss_ratio=profit_loss_ratio,
        lag=lag,
        omega=omega,
        t_stat=t_stat if sample_sufficient else None,
        p_value=p_value if sample_sufficient else None,
        t_stat_iid=t_iid if sample_sufficient else None,
        p_value_iid=p_iid if sample_sufficient else None,
        significant=bool(sample_sufficient and p_value is not None and p_value < alpha),
        sample_sufficient=sample_sufficient,
    )


def alpha_star(
    groups: Iterable[GroupStats],
    alpha: float = DEFAULT_ALPHA,
    min_sample: int = MIN_SAMPLE,
) -> tuple[float | None, float | None, float | None]:
    """Return ``(alpha_iid, alpha_nw, delta)`` over eligible groups."""
    eligible = [
        group
        for group in groups
        if group.n >= min_sample
        and group.p_value is not None
        and group.p_value_iid is not None
    ]
    if not eligible:
        return None, None, None
    alpha_iid = sum(
        1.0 for group in eligible if group.p_value_iid < alpha
    ) / len(eligible)
    alpha_nw = sum(
        1.0 for group in eligible if group.p_value < alpha
    ) / len(eligible)
    return alpha_iid, alpha_nw, alpha_iid - alpha_nw
