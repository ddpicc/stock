"""quant data foundation

Revision ID: 0001
Revises:
Create Date: 2026-06-23
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "stocks" not in sa.inspect(bind).get_table_names():
        from app.database import Base
        from app import models  # noqa: F401

        Base.metadata.create_all(bind=bind)
        return

    op.add_column("stocks", sa.Column("symbol", sa.String(24), nullable=True))
    op.add_column("stocks", sa.Column("listing_date", sa.Date(), nullable=True))
    op.add_column(
        "stocks", sa.Column("is_st", sa.Boolean(), nullable=False, server_default="false")
    )
    op.add_column(
        "stocks",
        sa.Column(
            "metadata_source",
            sa.String(32),
            nullable=False,
            server_default="tickflow",
        ),
    )
    op.execute(
        "UPDATE stocks SET symbol = CASE "
        "WHEN market = '沪' THEN code || '.SH' "
        "WHEN market = '深' THEN code || '.SZ' "
        "WHEN market = '京' THEN code || '.BJ' "
        "ELSE code END WHERE symbol IS NULL"
    )
    op.alter_column("stocks", "symbol", nullable=False)
    op.create_index("ix_stocks_symbol", "stocks", ["symbol"], unique=True)

    op.add_column(
        "scan_runs",
        sa.Column("watch_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "scan_runs",
        sa.Column("weak_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "scan_runs",
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "scan_runs",
        sa.Column("algorithm_version", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column("scan_runs", sa.Column("trade_date", sa.Date(), nullable=True))
    op.alter_column(
        "scan_runs", "status", server_default="pending", existing_type=sa.String(16)
    )
    op.alter_column("scan_runs", "error", type_=sa.Text(), existing_type=sa.String(512))

    op.alter_column("scan_results", "score", nullable=True, existing_type=sa.Float())
    op.alter_column(
        "scan_results", "grade", nullable=True, existing_type=sa.String(16)
    )
    op.add_column(
        "scan_results",
        sa.Column("status", sa.String(16), nullable=False, server_default="scored"),
    )
    op.add_column("scan_results", sa.Column("trade_date", sa.Date(), nullable=True))
    op.add_column(
        "scan_results",
        sa.Column("algorithm_version", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "scan_results", sa.Column("exclusion_reason", sa.Text(), nullable=True)
    )
    op.create_unique_constraint(
        "uq_scan_result_run_stock", "scan_results", ["run_id", "stock_code"]
    )

    op.create_table(
        "daily_bars",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stock_code", sa.String(16), sa.ForeignKey("stocks.code")),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("adjust", sa.String(24), nullable=False, server_default="forward"),
        sa.Column("source", sa.String(32), nullable=False, server_default="tickflow"),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "stock_code", "trade_date", name="uq_daily_bar_stock_date"
        ),
    )
    op.create_index("ix_daily_bars_stock_code", "daily_bars", ["stock_code"])
    op.create_index("ix_daily_bars_trade_date", "daily_bars", ["trade_date"])

    op.create_table(
        "money_flows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stock_code", sa.String(16), sa.ForeignKey("stocks.code")),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("net_amount", sa.Float(), nullable=False),
        sa.Column("net_amount_rate", sa.Float(), nullable=True),
        sa.Column(
            "source",
            sa.String(32),
            nullable=False,
            server_default="tushare_moneyflow",
        ),
        sa.Column("raw", sa.JSON(), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "stock_code", "trade_date", name="uq_money_flow_stock_date"
        ),
    )
    op.create_index("ix_money_flows_stock_code", "money_flows", ["stock_code"])
    op.create_index("ix_money_flows_trade_date", "money_flows", ["trade_date"])

    op.create_table(
        "factor_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stock_code", sa.String(16), sa.ForeignKey("stocks.code")),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("algorithm_version", sa.String(64), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("grade", sa.String(16), nullable=False),
        sa.Column("trend_score", sa.Float(), nullable=False),
        sa.Column("momentum_score", sa.Float(), nullable=False),
        sa.Column("slope", sa.Float(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("market_source", sa.String(32), nullable=False),
        sa.Column("money_flow_source", sa.String(32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "stock_code",
            "trade_date",
            "algorithm_version",
            name="uq_factor_snapshot_stock_date_version",
        ),
    )
    op.create_index(
        "ix_factor_snapshots_stock_code", "factor_snapshots", ["stock_code"]
    )
    op.create_index(
        "ix_factor_snapshots_trade_date", "factor_snapshots", ["trade_date"]
    )
    op.create_index(
        "ix_factor_snapshots_algorithm_version",
        "factor_snapshots",
        ["algorithm_version"],
    )


def downgrade() -> None:
    op.drop_table("factor_snapshots")
    op.drop_table("money_flows")
    op.drop_table("daily_bars")
    op.drop_constraint("uq_scan_result_run_stock", "scan_results", type_="unique")
    for column in ("exclusion_reason", "algorithm_version", "trade_date", "status"):
        op.drop_column("scan_results", column)
    for column in (
        "trade_date",
        "algorithm_version",
        "failed_count",
        "weak_count",
        "watch_count",
    ):
        op.drop_column("scan_runs", column)
    op.drop_index("ix_stocks_symbol", table_name="stocks")
    for column in ("metadata_source", "is_st", "listing_date", "symbol"):
        op.drop_column("stocks", column)
