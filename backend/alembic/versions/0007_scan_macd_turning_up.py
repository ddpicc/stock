"""scan MACD daily turning-up flag

Revision ID: 0007
Revises: 0006
Create Date: 2026-07-31

新增字段：
- scan_results.macd_turning_up: 扫描交易日当天是否为 DIF 上行拐点
  （对应 K 线图红色 ↑ 标志，区别于 macd_buy_active 多头持续态）。
- scan_runs.macd_turning_up_count: 本次扫描中当天为上行拐点的股票数。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("scan_runs")}
    result_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("scan_results")}
    if "macd_turning_up_count" not in run_columns:
        op.add_column(
            "scan_runs",
            sa.Column(
                "macd_turning_up_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )

    if "macd_turning_up" not in result_columns:
        op.add_column(
            "scan_results",
            sa.Column(
                "macd_turning_up",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )

    op.execute("UPDATE scan_runs SET macd_turning_up_count = 0")
    op.execute("UPDATE scan_results SET macd_turning_up = false")


def downgrade() -> None:
    with op.batch_alter_table("scan_results") as batch:
        batch.drop_column("macd_turning_up")

    with op.batch_alter_table("scan_runs") as batch:
        batch.drop_column("macd_turning_up_count")
