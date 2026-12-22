"""Add multipart reservation MIME metadata for file version uploads.

Revision ID: 20261222_v2_phase3
Revises: 20261222_v2_phase1
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261222_v2_phase3"
down_revision: str | None = "20261222_v2_phase1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "multipart_uploads",
        sa.Column("mime_type", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("multipart_uploads", "mime_type")
