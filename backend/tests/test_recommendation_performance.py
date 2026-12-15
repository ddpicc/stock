from __future__ import annotations

from datetime import date, timedelta
import math

import pytest

from app.algorithm.recommendation_performance import (
    DEFAULT_WINDOWS,
    EventPerformance,
    GroupStats,
    PriceBar,
    RecommendationEvent,
    WindowReturn,
    adaptive_lag,
    alpha_star,
    evaluate_event,
    newey_west,
    normal_cdf,
    overlap_ratio,
    summarize_group,
    two_sided_p,
)


def make_dates(count: int) -> list[date]:
    start = date(2026, 11, 2)
    return [start + timedelta(days=index) for index in range(count)]


def make_bars(dates: list[date], closes: list[float]) -> dict[date, PriceBar]:
    return {
        trade_date: PriceBar(
            trade_date=trade_date,
            open=10.0,
            high=10.0,
            low=10.0,
            close=close,
            volume=100.0,
        )
        for trade_date, close in zip(dates, closes)
    }


def make_event(entry_date: date, entry_price: float = 10.0) -> RecommendationEvent:
    return RecommendationEvent(
        event_id="evt-1",
        algorithm="100003",
        signal_type="双重信号",
        stock_code="000001",
        stock_name="测试股票",
        trade_date=entry_date - timedelta(days=1),
        entry_date=entry_date,
        entry_price=entry_price,
    )


def test_normal_cdf_and_two_sided_p() -> None:
    assert normal_cdf(0.0) == pytest.approx(0.5)
    assert normal_cdf(1.96) == pytest.approx(0.975, abs=1e-3)
    assert two_sided_p(1.96) == pytest.approx(0.05, abs=1e-3)
    assert two_sided_p(0.0) == pytest.approx(1.0)


def test_evaluate_event_computes_return_from_entry_open() -> None:
    dates = make_dates(10)
    bars = make_bars(dates, [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0])
    event = make_event(dates[2])

    result = evaluate_event(event, dates, bars, windows=(1, 2, 5))

    assert result.windows[1].status == "valid"
    assert result.windows[1].end_date == dates[3]
    assert result.windows[1].return_value == pytest.approx(13.0 / 10.0 - 1.0)
    assert result.windows[2].return_value == pytest.approx(14.0 / 10.0 - 1.0)
    assert result.windows[5].return_value == pytest.approx(17.0 / 10.0 - 1.0)


def test_evaluate_event_marks_pending_when_window_exceeds_calendar() -> None:
    dates = make_dates(5)
    bars = make_bars(dates, [10.0, 11.0, 12.0, 13.0, 14.0])
    event = make_event(dates[2])

    result = evaluate_event(event, dates, bars, windows=(2, 3))

    assert result.windows[2].status == "valid"
    assert result.windows[3].status == "pending"
    assert result.windows[3].return_value is None


def test_evaluate_event_marks_suspension_invalid() -> None:
    dates = make_dates(6)
    bars = make_bars(dates, [10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
    bars[dates[3]] = PriceBar(
        trade_date=dates[3], open=13.0, high=13.0, low=13.0, close=13.0, volume=0.0
    )
    event = make_event(dates[2])

    result = evaluate_event(event, dates, bars, windows=(2,))

    assert result.windows[2].status == "invalid"
    assert "无有效行情" in (result.windows[2].reason or "")


def test_evaluate_event_marks_entry_invalid_without_bar() -> None:
    dates = make_dates(5)
    bars = make_bars(dates, [10.0, 11.0, 12.0, 13.0, 14.0])
    event = make_event(dates[2])
    bars.pop(dates[2])

    result = evaluate_event(event, dates, bars, windows=(2,))

    assert result.windows[2].status == "invalid"
    assert "入场日" in (result.windows[2].reason or "")


def test_overlap_ratio_and_adaptive_lag() -> None:
    assert overlap_ratio(0, 0, 5) == pytest.approx(1.0)
    assert overlap_ratio(0, 2, 5) == pytest.approx(0.6)
    assert overlap_ratio(0, 5, 5) == pytest.approx(0.0)

    # Pair overlaps for indices 0,1,2 with N=3:
    # (0,1)=2/3, (0,2)=1/3, (1,2)=2/3 -> median=2/3 -> ceil(2)=2
    assert adaptive_lag([0, 1, 2], 3) == 2
    assert adaptive_lag([], 5) == 1
    assert adaptive_lag([0, 10], 5) == 1


def test_newey_west_matches_manual_bartlett_calculation() -> None:
    omega, t_stat, p_value = newey_west([0.1, 0.2, 0.3], lag=1)

    # mean=0.2, gamma0=0.02/3, gamma1=0, omega=0.02/3
    assert omega == pytest.approx(0.02 / 3)
    assert t_stat == pytest.approx(0.2 / math.sqrt((0.02 / 3) / 3))
    assert p_value == pytest.approx(2.0 * (1.0 - normal_cdf(abs(t_stat))))


def make_performance(event: RecommendationEvent, value: float, entry_index: int) -> EventPerformance:
    return EventPerformance(
        event=event,
        windows={
            3: WindowReturn(
                window=3,
                end_date=event.entry_date + timedelta(days=3),
                end_price=10.0 * (1.0 + value),
                return_value=value,
                status="valid",
            )
        },
    )


def test_summarize_group_win_rate_and_profit_loss_ratio() -> None:
    dates = make_dates(5)
    events = [
        make_event(dates[0]),
        make_event(dates[1]),
        make_event(dates[2]),
    ]
    performances = [
        make_performance(events[0], 0.1, 0),
        make_performance(events[1], 0.2, 1),
        make_performance(events[2], -0.1, 2),
    ]

    stats = summarize_group(
        performances,
        algorithm="100003",
        signal_type="双重信号",
        window=3,
        entry_index_by_event={"evt-1": 0},  # only one event indexed; fallback ordinal
        min_sample=2,
    )

    assert stats.n == 3
    assert stats.mean_return == pytest.approx(0.2 / 3)
    assert stats.win_rate == pytest.approx(2 / 3)
    assert stats.profit_loss_ratio == pytest.approx(1.5)
    assert stats.sample_sufficient is True


def test_alpha_star_uses_equal_weighted_eligible_groups() -> None:
    groups = [
        GroupStats(
            algorithm="a", signal_type="x", window=3, n=20,
            mean_return=0.01, win_rate=0.6, profit_loss_ratio=1.2,
            lag=1, omega=0.1, t_stat=2.0, p_value=0.04,
            t_stat_iid=2.4, p_value_iid=0.01, significant=True,
            sample_sufficient=True,
        ),
        GroupStats(
            algorithm="b", signal_type="x", window=3, n=20,
            mean_return=0.0, win_rate=0.5, profit_loss_ratio=None,
            lag=1, omega=0.1, t_stat=0.5, p_value=0.6,
            t_stat_iid=0.6, p_value_iid=0.55, significant=False,
            sample_sufficient=True,
        ),
        GroupStats(
            algorithm="c", signal_type="x", window=3, n=5,
            mean_return=0.0, win_rate=0.5, profit_loss_ratio=None,
            lag=1, omega=None, t_stat=None, p_value=None,
            t_stat_iid=None, p_value_iid=None, significant=False,
            sample_sufficient=False,
        ),
    ]

    alpha_iid, alpha_nw, delta = alpha_star(groups, alpha=0.05)

    assert alpha_iid == pytest.approx(0.5)
    assert alpha_nw == pytest.approx(0.5)
    assert delta == pytest.approx(0.0)
