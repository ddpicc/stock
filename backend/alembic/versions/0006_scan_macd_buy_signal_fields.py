"""scan MACD buy signal fields

Revision ID: 0006
Revises: 0005
Create Date: 2026-07-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("scan_runs")}
    result_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("scan_results")}
    if "macd_buy_triggered_count" not in run_columns:
        op.add_column(
            "scan_runs",
            sa.Column(
                "macd_buy_triggered_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )
    if "macd_buy_active_count" not in run_columns:
        op.add_column(
            "scan_runs",
            sa.Column(
                "macd_buy_active_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )

    if "macd_buy_triggered_today" not in result_columns:
        op.add_column(
            "scan_results",
            sa.Column(
                "macd_buy_triggered_today",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
    if "macd_buy_active" not in result_columns:
        op.add_column(
            "scan_results",
            sa.Column(
                "macd_buy_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
    if "macd_buy_recent_trigger_date" not in result_columns:
        op.add_column("scan_results", sa.Column("macd_buy_recent_trigger_date", sa.Date(), nullable=True))

    op.execute("UPDATE scan_runs SET macd_buy_triggered_count = 0, macd_buy_active_count = 0")
    op.execute(
        "UPDATE scan_results "
        "SET macd_buy_triggered_today = false, macd_buy_active = false, macd_buy_recent_trigger_date = NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("scan_results") as batch:
        batch.drop_column("macd_buy_recent_trigger_date")
        batch.drop_column("macd_buy_active")
        batch.drop_column("macd_buy_triggered_today")

    with op.batch_alter_table("scan_runs") as batch:
        batch.drop_column("macd_buy_active_count")
        batch.drop_column("macd_buy_triggered_count")
