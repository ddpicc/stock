"""single-stock v1 with Tushare fund flow

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-23
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("money_flows") as batch:
        batch.alter_column(
            "source",
            existing_type=sa.String(32),
            server_default="tushare_moneyflow",
        )


def downgrade() -> None:
    with op.batch_alter_table("money_flows") as batch:
        batch.alter_column(
            "source",
            existing_type=sa.String(32),
            server_default="tushare_moneyflow",
        )
