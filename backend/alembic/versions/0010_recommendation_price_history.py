"""recommendation performance price history

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-14
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "price_history" not in tables:
        op.create_table(
            "price_history",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "stock_code",
                sa.String(length=16),
                sa.ForeignKey("stocks.code"),
                nullable=False,
            ),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("open", sa.Float(), nullable=False),
            sa.Column("high", sa.Float(), nullable=False),
            sa.Column("low", sa.Float(), nullable=False),
            sa.Column("close", sa.Float(), nullable=False),
            sa.Column("volume", sa.Float(), nullable=False),
            sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
            sa.Column("adj_factor", sa.Float(), nullable=False, server_default="1"),
            sa.Column(
                "source",
                sa.String(length=32),
                nullable=False,
                server_default="tushare_daily_adj_factor",
            ),
            sa.Column(
                "fetched_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint(
                "stock_code", "trade_date", name="uq_price_history_stock_date"
            ),
        )
        op.create_index(
            "ix_price_history_stock_code", "price_history", ["stock_code"]
        )
        op.create_index(
            "ix_price_history_trade_date", "price_history", ["trade_date"]
        )
    if "price_sync_days" not in tables:
        op.create_table(
            "price_sync_days",
            sa.Column("trade_date", sa.Date(), primary_key=True),
            sa.Column(
                "fetched_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )


def downgrade() -> None:
    op.drop_table("price_sync_days")
    op.drop_table("price_history")
