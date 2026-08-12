"""scan MACD both-signal count

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-31

新增字段 scan_runs.macd_both_signal_count：扫描交易日当天同时满足
买入触发(macd_buy_triggered_today)与上行拐点(macd_turning_up)的股票数。
两者均已在 0006/0007 落库，故无需新增 scan_results 列，仅汇总计数。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("scan_runs")}
    if "macd_both_signal_count" not in columns:
        op.add_column(
            "scan_runs",
            sa.Column(
                "macd_both_signal_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )

    op.execute("UPDATE scan_runs SET macd_both_signal_count = 0")


def downgrade() -> None:
    with op.batch_alter_table("scan_runs") as batch:
        batch.drop_column("macd_both_signal_count")
