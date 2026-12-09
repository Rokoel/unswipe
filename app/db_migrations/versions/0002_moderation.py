"""Moderation audit data and public venue metadata."""

from alembic import op

revision = "0002_moderation"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE reports ADD COLUMN IF NOT EXISTS reviewed_by INT REFERENCES users"
    )
    op.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ")
    op.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS resolution TEXT")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
    op.execute("ALTER TABLE venues ADD COLUMN IF NOT EXISTS lat DOUBLE PRECISION")
    op.execute("ALTER TABLE venues ADD COLUMN IF NOT EXISTS lon DOUBLE PRECISION")


def downgrade():
    raise RuntimeError("Preserve audit data")
