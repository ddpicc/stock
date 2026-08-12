"""independent 100004 strategy persistence

Revision ID: 0009
Revises: 0008
Create Date: 2026-08-09
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    # A new database is bootstrapped by revision 0001 through current ORM
    # metadata, which already contains these tables.  Existing deployments
    # reaching 0009 do not, and receive the explicit DDL below.
    if {"strategy_runs", "strategy_signals", "strategy_states"}.issubset(existing_tables):
        return
    op.create_table(
        "strategy_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("algorithm_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("success_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("open_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("add_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reduce_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("close_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hold_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unavailable_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("trade_date", "algorithm_version", name="uq_strategy_run_trade_date_version"),
    )
    op.create_index("ix_strategy_runs_trade_date", "strategy_runs", ["trade_date"])
    op.create_index("ix_strategy_runs_algorithm_version", "strategy_runs", ["algorithm_version"])
    op.create_table(
        "strategy_signals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("strategy_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stock_code", sa.String(length=16), sa.ForeignKey("stocks.code"), nullable=False),
        sa.Column("stock_name", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("market", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("algorithm_version", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False, server_default="unavailable"),
        sa.Column("position_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("position_after", sa.Float(), nullable=False, server_default="0"),
        sa.Column("average_cost_after", sa.Float(), nullable=True),
        sa.Column("entry_level", sa.Integer(), nullable=True),
        sa.Column("sell_rule", sa.String(length=16), nullable=True),
        sa.Column("environment_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("run_id", "stock_code", name="uq_strategy_signal_run_stock"),
    )
    for name, columns in (("ix_strategy_signals_run_id", ["run_id"]), ("ix_strategy_signals_stock_code", ["stock_code"]), ("ix_strategy_signals_trade_date", ["trade_date"]), ("ix_strategy_signals_algorithm_version", ["algorithm_version"]), ("ix_strategy_signals_action", ["action"])):
        op.create_index(name, "strategy_signals", columns)
    op.create_table(
        "strategy_states",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("stock_code", sa.String(length=16), sa.ForeignKey("stocks.code"), nullable=False),
        sa.Column("algorithm_version", sa.String(length=64), nullable=False),
        sa.Column("state_date", sa.Date(), nullable=False),
        sa.Column("position", sa.Float(), nullable=False, server_default="0"),
        sa.Column("average_cost", sa.Float(), nullable=True),
        sa.Column("cooldown_remaining", sa.JSON(), nullable=False),
        sa.Column("last_buy_dates", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("stock_code", "algorithm_version", name="uq_strategy_state_stock_version"),
    )
    op.create_index("ix_strategy_states_stock_code", "strategy_states", ["stock_code"])
    op.create_index("ix_strategy_states_algorithm_version", "strategy_states", ["algorithm_version"])
    op.create_index("ix_strategy_states_state_date", "strategy_states", ["state_date"])


def downgrade() -> None:
    op.drop_table("strategy_states")
    op.drop_table("strategy_signals")
    op.drop_table("strategy_runs")
