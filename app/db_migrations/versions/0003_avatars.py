"""Locally stored and access-controlled profile images."""

from alembic import op

revision = "0003_avatars"
down_revision = "0002_moderation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "CREATE TABLE IF NOT EXISTS profile_images(user_id INT PRIMARY KEY REFERENCES users(id), image BYTEA NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )


def downgrade():
    raise RuntimeError("Preserve uploaded profile images")
