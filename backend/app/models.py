"""ORM models for single-stock scoring data and results."""
from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Stock(Base):
    """A tradable stock, refreshed when the market snapshot is fetched."""

    __tablename__ = "stocks"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    market: Mapped[str] = mapped_column(String(16), default="")  # 沪/深/创/科...
    listing_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_st: Mapped[bool] = mapped_column(Boolean, default=False)
    metadata_source: Mapped[str] = mapped_column(String(32), default="tickflow")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    daily_bars: Mapped[List["DailyBar"]] = relationship(back_populates="stock")
    money_flows: Mapped[List["MoneyFlow"]] = relationship(back_populates="stock")
    factor_snapshots: Mapped[List["FactorSnapshot"]] = relationship(
        back_populates="stock"
    )
    scan_results: Mapped[List["ScanResult"]] = relationship(back_populates="stock")


class DailyBar(Base):
    """Cached forward-adjusted TickFlow daily bar."""

    __tablename__ = "daily_bars"
    __table_args__ = (
        UniqueConstraint("stock_code", "trade_date", name="uq_daily_bar_stock_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stock_code: Mapped[str] = mapped_column(ForeignKey("stocks.code"), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)
    amount: Mapped[float] = mapped_column(Float)
    adjust: Mapped[str] = mapped_column(String(24), default="forward")
    source: Mapped[str] = mapped_column(String(32), default="tickflow")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    stock: Mapped["Stock"] = relationship(back_populates="daily_bars")


class MoneyFlow(Base):
    """Cached Tushare single-stock fund-flow record."""

    __tablename__ = "money_flows"
    __table_args__ = (
        UniqueConstraint(
            "stock_code", "trade_date", name="uq_money_flow_stock_date"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stock_code: Mapped[str] = mapped_column(ForeignKey("stocks.code"), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    net_amount: Mapped[float] = mapped_column(Float)
    net_amount_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="tushare_moneyflow")
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    stock: Mapped["Stock"] = relationship(back_populates="money_flows")


class FactorSnapshot(Base):
    """Persisted, versioned algorithm result for one stock and trade date."""

    __tablename__ = "factor_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "stock_code",
            "trade_date",
            "algorithm_version",
            name="uq_factor_snapshot_stock_date_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stock_code: Mapped[str] = mapped_column(ForeignKey("stocks.code"), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    algorithm_version: Mapped[str] = mapped_column(String(64), index=True)
    score: Mapped[float] = mapped_column(Float)
    grade: Mapped[str] = mapped_column(String(16))
    trend_score: Mapped[float] = mapped_column(Float)
    momentum_score: Mapped[float] = mapped_column(Float)
    slope: Mapped[float] = mapped_column(Float)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    market_source: Mapped[str] = mapped_column(
        String(32), default="tushare_daily_adj_factor"
    )
    money_flow_source: Mapped[str] = mapped_column(
        String(32), default="tushare_moneyflow"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    stock: Mapped["Stock"] = relationship(back_populates="factor_snapshots")


class ScanRun(Base):
    """One full-market scan execution for a trade date."""

    __tablename__ = "scan_runs"
    __table_args__ = (
        UniqueConstraint(
            "trade_date",
            "algorithm_version",
            name="uq_scan_run_trade_date_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    algorithm_version: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    total: Mapped[int] = mapped_column(Integer, default=0)
    quality_count: Mapped[int] = mapped_column(Integer, default=0)
    watch_count: Mapped[int] = mapped_column(Integer, default=0)
    weak_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    excluded_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    macd_buy_triggered_count: Mapped[int] = mapped_column(Integer, default=0)
    macd_buy_active_count: Mapped[int] = mapped_column(Integer, default=0)
    # 扫描交易日当天为 DIF 上行拐点(direction="up")的股票数
    macd_turning_up_count: Mapped[int] = mapped_column(Integer, default=0)
    # 扫描交易日当天同时满足买入触发与上行拐点的股票数
    macd_both_signal_count: Mapped[int] = mapped_column(Integer, default=0)
    # True 表示本次扫描虽正常跑完(status=done)，但无任何有效评分(success_count==0)，
    # 典型是当日行情/资金流尚未对齐。查看结果时应提示用户而非展示空列表。
    zero_effective: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data_sources: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    results: Mapped[List["ScanResult"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ScanResult(Base):
    """Per-stock result produced by one market scan."""

    __tablename__ = "scan_results"
    __table_args__ = (
        UniqueConstraint("run_id", "stock_code", name="uq_scan_result_run_stock"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("scan_runs.id", ondelete="CASCADE"), index=True
    )
    stock_code: Mapped[str] = mapped_column(ForeignKey("stocks.code"), index=True)
    stock_name: Mapped[str] = mapped_column(String(64), default="")
    market: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(16), default="scored")
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    algorithm_version: Mapped[str] = mapped_column(String(64), index=True)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    grade: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    trend_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    momentum_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    slope: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    macd_buy_triggered_today: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    macd_buy_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    # 扫描交易日当天是否为 DIF 上行拐点（对应 K 线图上的红色 ↑ 标志）
    macd_turning_up: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    macd_buy_recent_trigger_date: Mapped[Optional[date]] = mapped_column(
        Date, nullable=True
    )
    exclusion_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    factors: Mapped[dict] = mapped_column(JSON, default=dict)
    data_sources: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    run: Mapped["ScanRun"] = relationship(back_populates="results")
    stock: Mapped["Stock"] = relationship(back_populates="scan_results")
