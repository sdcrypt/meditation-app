"""Track breathing attempts alongside audio sessions."""
import sqlalchemy as sa
from alembic import op

revision = "20261230_0018"
down_revision = "20260725_0017"
branch_labels = depends_on = None


def upgrade():
    op.add_column("meditation_sessions", sa.Column("breathing_key", sa.String(36)))
    op.add_column("meditation_sessions", sa.Column("breathing", sa.JSON()))
    op.create_index("uq_breathing_key", "meditation_sessions", ["breathing_key"], unique=True)


def downgrade():
    # Avoid silently removing practice history or leaving orphaned activity.
    if op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM meditation_sessions WHERE breathing_key IS NOT NULL"
    )):
        raise RuntimeError("Archive and remove breathing sessions before downgrading")
    op.drop_index("uq_breathing_key", table_name="meditation_sessions")
    op.drop_column("meditation_sessions", "breathing")
    op.drop_column("meditation_sessions", "breathing_key")
