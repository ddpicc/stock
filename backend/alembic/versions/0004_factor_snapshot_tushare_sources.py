"""factor snapshot tushare sources

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("factor_snapshots") as batch:
        batch.alter_column(
            "market_source",
            existing_type=sa.String(32),
            server_default="tushare_daily_adj_factor",
        )
    op.create_index(
        "ix_factor_snapshots_stock_version_trade_date",
        "factor_snapshots",
        ["stock_code", "algorithm_version", "trade_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_factor_snapshots_stock_version_trade_date",
        table_name="factor_snapshots",
    )
    with op.batch_alter_table("factor_snapshots") as batch:
        batch.alter_column(
            "market_source",
            existing_type=sa.String(32),
            server_default="tickflow",
        )
