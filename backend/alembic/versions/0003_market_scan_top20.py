"""market scan top20

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-26
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    bind = op.get_bind()
    return name in sa.inspect(bind).get_table_names()


def _columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    if not _has_table("scan_runs"):
        op.create_table(
            "scan_runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("algorithm_version", sa.String(64), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="running"),
            sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("success_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("excluded_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("data_sources", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint(
                "trade_date",
                "algorithm_version",
                name="uq_scan_run_trade_date_version",
            ),
        )
        op.create_index("ix_scan_runs_trade_date", "scan_runs", ["trade_date"])
        op.create_index(
            "ix_scan_runs_algorithm_version", "scan_runs", ["algorithm_version"]
        )
    else:
        cols = _columns("scan_runs")
        with op.batch_alter_table("scan_runs") as batch:
            if "trade_date" not in cols:
                batch.add_column(sa.Column("trade_date", sa.Date(), nullable=True))
            if "algorithm_version" not in cols:
                batch.add_column(
                    sa.Column("algorithm_version", sa.String(64), nullable=False, server_default="")
                )
            if "success_count" not in cols:
                batch.add_column(
                    sa.Column("success_count", sa.Integer(), nullable=False, server_default="0")
                )
            if "excluded_count" not in cols:
                batch.add_column(
                    sa.Column("excluded_count", sa.Integer(), nullable=False, server_default="0")
                )
            if "failed_count" not in cols:
                batch.add_column(
                    sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0")
                )
            if "data_sources" not in cols:
                batch.add_column(sa.Column("data_sources", sa.JSON(), nullable=False, server_default="{}"))

    if not _has_table("scan_results"):
        op.create_table(
            "scan_results",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "run_id",
                sa.Integer(),
                sa.ForeignKey("scan_runs.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("stock_code", sa.String(16), sa.ForeignKey("stocks.code"), nullable=False),
            sa.Column("stock_name", sa.String(64), nullable=False, server_default=""),
            sa.Column("market", sa.String(16), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="scored"),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("algorithm_version", sa.String(64), nullable=False),
            sa.Column("score", sa.Float(), nullable=True),
            sa.Column("grade", sa.String(16), nullable=True),
            sa.Column("trend_score", sa.Float(), nullable=True),
            sa.Column("momentum_score", sa.Float(), nullable=True),
            sa.Column("slope", sa.Float(), nullable=True),
            sa.Column("exclusion_reason", sa.Text(), nullable=True),
            sa.Column("factors", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("data_sources", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint("run_id", "stock_code", name="uq_scan_result_run_stock"),
        )
        op.create_index("ix_scan_results_run_id", "scan_results", ["run_id"])
        op.create_index("ix_scan_results_stock_code", "scan_results", ["stock_code"])
        op.create_index("ix_scan_results_trade_date", "scan_results", ["trade_date"])
        op.create_index(
            "ix_scan_results_algorithm_version",
            "scan_results",
            ["algorithm_version"],
        )
    else:
        cols = _columns("scan_results")
        with op.batch_alter_table("scan_results") as batch:
            if "stock_name" not in cols:
                batch.add_column(sa.Column("stock_name", sa.String(64), nullable=False, server_default=""))
            if "market" not in cols:
                batch.add_column(sa.Column("market", sa.String(16), nullable=False, server_default=""))
            if "status" not in cols:
                batch.add_column(sa.Column("status", sa.String(16), nullable=False, server_default="scored"))
            if "trade_date" not in cols:
                batch.add_column(sa.Column("trade_date", sa.Date(), nullable=True))
            if "algorithm_version" not in cols:
                batch.add_column(sa.Column("algorithm_version", sa.String(64), nullable=False, server_default=""))
            if "trend_score" not in cols:
                batch.add_column(sa.Column("trend_score", sa.Float(), nullable=True))
            if "momentum_score" not in cols:
                batch.add_column(sa.Column("momentum_score", sa.Float(), nullable=True))
            if "slope" not in cols:
                batch.add_column(sa.Column("slope", sa.Float(), nullable=True))
            if "exclusion_reason" not in cols:
                batch.add_column(sa.Column("exclusion_reason", sa.Text(), nullable=True))
            if "data_sources" not in cols:
                batch.add_column(sa.Column("data_sources", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_table("scan_results")
    op.drop_table("scan_runs")
