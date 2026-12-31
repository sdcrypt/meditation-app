"""Store breathing defaults per account."""
import sqlalchemy as sa
from alembic import op

revision = "20261231_0019"
down_revision = "20261230_0018"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "breathing_preferences",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("settings", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("breathing_preferences")
