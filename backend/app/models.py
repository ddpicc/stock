"""ORM models for stocks, scan runs and scan results."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Stock(Base):
    """A tradable stock, refreshed when the market snapshot is fetched."""

    __tablename__ = "stocks"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    market: Mapped[str] = mapped_column(String(16), default="")  # 沪/深/创/科...
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    results: Mapped[List["ScanResult"]] = relationship(back_populates="stock")


class ScanRun(Base):
    """One execution of the full-market scan."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # running / done / failed
    status: Mapped[str] = mapped_column(String(16), default="running")
    total: Mapped[int] = mapped_column(Integer, default=0)
    quality_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)

    results: Mapped[List["ScanResult"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ScanResult(Base):
    """Per-stock score produced by a single scan run."""

    __tablename__ = "scan_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("scan_runs.id", ondelete="CASCADE"), index=True
    )
    stock_code: Mapped[str] = mapped_column(
        ForeignKey("stocks.code"), index=True
    )
    score: Mapped[float] = mapped_column(Float)
    # quality / watch
    grade: Mapped[str] = mapped_column(String(16))
    # Sub-factor breakdown. Empty dict for the placeholder factor.
    factors: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    run: Mapped["ScanRun"] = relationship(back_populates="results")
    stock: Mapped["Stock"] = relationship(back_populates="results")
