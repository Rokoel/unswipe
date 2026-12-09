"""Baseline schema, compatible with databases created by the original demo."""

from pathlib import Path

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_name("initial.sql").read_text())


def downgrade():
    raise RuntimeError("Destructive baseline downgrade is intentionally disabled")
