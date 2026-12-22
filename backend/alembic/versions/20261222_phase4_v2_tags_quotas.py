"""Allow self-service quota adjustments down to zero.

Revision ID: 20261222_v2_phase4
Revises: 20261222_v2_phase3
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261222_v2_phase4"
down_revision: str | None = "20261222_v2_phase3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("positive_quota", "users", type_="check")
    op.create_check_constraint(
        "nonnegative_quota",
        "users",
        "quota_limit_bytes >= 0",
    )


def downgrade() -> None:
    op.drop_constraint("nonnegative_quota", "users", type_="check")
    op.create_check_constraint(
        "positive_quota",
        "users",
        "quota_limit_bytes > 0",
    )
