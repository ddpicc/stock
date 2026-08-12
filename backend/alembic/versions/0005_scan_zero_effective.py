"""scan run zero_effective flag

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-17
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("scan_runs")}
    if "zero_effective" not in columns:
        op.add_column(
            "scan_runs",
            sa.Column("zero_effective", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
    # 回填存量数据：success_count==0 的 done run 标记为无效评分（数据未对齐等情况）
    op.execute("UPDATE scan_runs SET zero_effective = (success_count = 0)")


def downgrade() -> None:
    with op.batch_alter_table("scan_runs") as batch:
        batch.drop_column("zero_effective")
