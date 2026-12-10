"""align legacy columns: columns added by the old ad-hoc ALTERs were nullable; the models say NOT NULL

Revision ID: 0002_align_legacy
Revises: 0001_baseline
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_align_legacy"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

_COLS = [("iv_jobs", "jd_filename", sa.String(300), "''"),
         ("iv_segments", "source", sa.String(20), "'live'"),
         ("iv_segments", "idx", sa.Integer(), "0")]


def upgrade() -> None:
    for table, col, typ, default in _COLS:
        op.execute(f"UPDATE {table} SET {col} = {default} WHERE {col} IS NULL")
        op.alter_column(table, col, existing_type=typ, nullable=False)


def downgrade() -> None:
    for table, col, typ, _ in _COLS:
        op.alter_column(table, col, existing_type=typ, nullable=True)
