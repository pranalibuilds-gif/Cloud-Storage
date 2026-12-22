"""Align activity owner deletion with account cleanup.

Revision ID: 20261222_v2_phase5
Revises: 20261222_v2_phase4
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261222_v2_phase5"
down_revision: str | None = "20261222_v2_phase4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "fk_activities_owner_id_users",
        "activities",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_activities_owner_id_users",
        "activities",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_activities_owner_id_users",
        "activities",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_activities_owner_id_users",
        "activities",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="RESTRICT",
    )
