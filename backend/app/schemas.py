"""Pydantic request/response schemas for the public API."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HealthOut(BaseModel):
    status: Literal["ok"] = "ok"
    env: str


class StockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    market: str


class PriceBarOut(BaseModel):
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    net_amount: float


class MacdPointOut(BaseModel):
    trade_date: date
    dif: float
    dea: float
    v_dif: float
    a_dif: float


class TurningPointOut(BaseModel):
    trade_date: date
    direction: Literal["up", "down"]
    confidence: float = Field(..., ge=0, le=1)
    v_dif: float
    a_dif: float
    dif: float
    dea: float
    threshold: float


class OpenPositionSignalPointOut(BaseModel):
    trade_date: date
    active: bool
    triggered: bool
    dif: float
    dea: float
    bar: float
    a_dif: float
    a_dea: float


class OpenPositionSignalSummaryOut(BaseModel):
    trade_date: date
    active: bool
    triggered_today: bool
    recent_window_days: int
    recent_trigger_date: date | None = None


class RealtimeMacdPointOut(BaseModel):
    trade_time: datetime
    dif: float
    dea: float
    v_dif: float
    a_dif: float


class RealtimeTurningPointOut(BaseModel):
    trade_time: datetime
    direction: Literal["up", "down"]
    confidence: float = Field(..., ge=0, le=1)
    v_dif: float
    a_dif: float
    dif: float
    dea: float
    threshold: float


class RealtimeMacdOut(BaseModel):
    code: str
    period: str
    realtime_price: float
    realtime_time: datetime
    is_market_open: bool
    macd_points: list[RealtimeMacdPointOut]
    turning_points: list[RealtimeTurningPointOut]
    open_position_signal: OpenPositionSignalSummaryOut | None = None


class ScoreHistoryPointOut(BaseModel):
    trade_date: date
    score: float = Field(..., ge=0, le=100)
    grade: Literal["quality", "watch", "weak"]
    trend_score: float
    momentum_score: float
    slope: float


class ScoreDataSummaryOut(BaseModel):
    bars_count: int
    latest_close: float
    change_pct: float | None = None
    volume: float
    amount: float
    net_amount: float
    net_amount_10d: float
    high_60d: float
    low_60d: float


class ScoreOut(BaseModel):
    """Single-stock latest persisted score plus recent score history."""

    code: str
    name: str
    market: str
    score: float = Field(..., ge=0, le=100)
    grade: Literal["quality", "watch", "weak"]
    factors: dict
    trade_date: date
    algorithm_version: str
    trend_score: float
    momentum_score: float
    slope: float
    data_sources: dict[str, str]
    score_history: list[ScoreHistoryPointOut] = []
    price_bars: list[PriceBarOut] = []
    macd_points: list[MacdPointOut] = []
    turning_points: list[TurningPointOut] = []
    open_position_signals: list[OpenPositionSignalPointOut] = []
    open_position_signal: OpenPositionSignalSummaryOut | None = None
    data_summary: ScoreDataSummaryOut | None = None
    data_complete: bool = True
    exclusion_reason: str | None = None


class ScanTriggerOut(BaseModel):
    run_id: int
    status: str
    trade_date: date
    algorithm_version: str
    message: str


class ScanTriggerIn(BaseModel):
    trade_date: date | None = None


class ScanCancelIn(BaseModel):
    reason: str | None = None


class ScanRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trade_date: date
    algorithm_version: str
    status: str
    total: int
    quality_count: int = 0
    watch_count: int = 0
    weak_count: int = 0
    success_count: int
    excluded_count: int
    failed_count: int
    macd_buy_triggered_count: int = 0
    macd_buy_active_count: int = 0
    macd_turning_up_count: int = 0
    macd_both_signal_count: int = 0
    # 是否为「跑完但无有效评分」的无效扫描（success_count==0，如数据未对齐）
    zero_effective: bool = False
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None

    @field_validator(
        "macd_buy_triggered_count",
        "macd_buy_active_count",
        "macd_turning_up_count",
        "macd_both_signal_count",
        mode="before",
    )
    @classmethod
    def _zero_missing_signal_counts(cls, value: int | None) -> int:
        return 0 if value is None else value


class ScanResultOut(BaseModel):
    code: str
    name: str
    market: str
    score: float
    grade: Literal["quality", "watch", "weak"]
    trend_score: float
    momentum_score: float
    slope: float
    trade_date: date
    algorithm_version: str
    macd_buy_triggered_today: bool = False
    macd_buy_active: bool = False
    macd_turning_up: bool = False
    macd_buy_recent_trigger_date: date | None = None


class ScanLatestOut(BaseModel):
    requested_trade_date: date | None = None
    resolved_trade_date: date | None = None
    fallback_applied: bool = False
    run: ScanRunOut | None
    results: list[ScanResultOut]
    macd_buy_results: list[ScanResultOut] = []
    macd_buy_active_results: list[ScanResultOut] = []
    macd_turning_up_results: list[ScanResultOut] = []
    macd_both_signal_results: list[ScanResultOut] = []
    macd_both_open_results: list[ScanResultOut] = []


class ScanTradeDatesOut(BaseModel):
    trade_dates: list[date]


StrategyAction = Literal["open", "add", "hold", "reduce", "close", "unavailable"]


class StrategyRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trade_date: date
    algorithm_version: str
    status: str
    total: int
    success_count: int
    open_count: int
    add_count: int
    reduce_count: int
    close_count: int
    hold_count: int
    unavailable_count: int
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None


class StrategySignalOut(BaseModel):
    code: str
    name: str
    market: str
    trade_date: date
    algorithm_version: str
    action: StrategyAction
    position_delta: float
    position_after: float
    average_cost_after: float | None = None
    entry_level: int | None = None
    sell_rule: str | None = None
    environment_allowed: bool
    details: dict = Field(default_factory=dict)


class StrategyLatestOut(BaseModel):
    run: StrategyRunOut | None = None
    open_signals: list[StrategySignalOut] = Field(default_factory=list)
    add_signals: list[StrategySignalOut] = Field(default_factory=list)
    sell_signals: list[StrategySignalOut] = Field(default_factory=list)


class StrategyStockOut(BaseModel):
    latest: StrategySignalOut | None = None
    history: list[StrategySignalOut] = Field(default_factory=list)


class RecommendationWindowOut(BaseModel):
    window: int
    end_date: date | None = None
    end_price: float | None = None
    return_value: float | None = None
    status: Literal["valid", "pending", "invalid"]
    reason: str | None = None


class RecommendationEventOut(BaseModel):
    event_id: str
    algorithm: str
    signal_type: str
    event_kind: str = ""
    stock_code: str
    stock_name: str
    trade_date: date
    entry_date: date
    entry_price: float
    entry_price_raw: float | None = None
    composite: bool = False
    windows: list[RecommendationWindowOut] = Field(default_factory=list)


class RecommendationGroupOut(BaseModel):
    algorithm: str
    signal_type: str
    window: int
    n: int
    mean_return: float | None = None
    win_rate: float | None = None
    profit_loss_ratio: float | None = None
    lag: int = 0
    omega: float | None = None
    t_stat: float | None = None
    p_value: float | None = None
    t_stat_iid: float | None = None
    p_value_iid: float | None = None
    significant: bool = False
    sample_sufficient: bool = False


class RecommendationSummaryOut(BaseModel):
    event_count: int
    valid_count: int
    pending_count: int
    invalid_count: int
    groups: list[RecommendationGroupOut] = Field(default_factory=list)
    alpha_iid: float | None = None
    alpha_nw: float | None = None
    delta_alpha: float | None = None
    alpha0: float = 0.05
    min_sample: int = 20
    events: list[RecommendationEventOut] = Field(default_factory=list)
