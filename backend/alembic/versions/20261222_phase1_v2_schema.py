"""Add the v2 file versions, multipart, tags, and activity schema.

Revision ID: 20261222_v2_phase1
Revises: 20261127_auth_email
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261222_v2_phase1"
down_revision: str | None = "20261127_auth_email"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "file_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mime_type", sa.String(length=255), nullable=False),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version_number > 0", name="positive_version_number"),
        sa.CheckConstraint("size_bytes >= 0", name="version_size_nonnegative"),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["files.id"],
            name="fk_file_versions_file_id_files",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name="fk_file_versions_created_by_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_file_versions"),
        sa.UniqueConstraint(
            "file_id",
            "version_number",
            name="uq_file_versions_file_version",
        ),
    )
    op.create_index(
        "ix_file_versions_file_number",
        "file_versions",
        ["file_id", sa.text("version_number DESC")],
    )

    op.create_table(
        "multipart_uploads",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("upload_id", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("declared_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'aborted', 'expired')",
            name="valid_multipart_status",
        ),
        sa.CheckConstraint(
            "declared_size_bytes >= 0",
            name="multipart_size_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["files.id"],
            name="fk_multipart_uploads_file_id_files",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name="fk_multipart_uploads_owner_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_multipart_uploads"),
        sa.UniqueConstraint("upload_id", name="uq_multipart_uploads_upload_id"),
    )
    op.create_index(
        "ix_multipart_uploads_owner_status",
        "multipart_uploads",
        ["owner_id", "status"],
    )
    op.create_index(
        "ix_multipart_uploads_expiry",
        "multipart_uploads",
        ["expires_at"],
    )

    op.create_table(
        "tags",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(name) > 0", name="tag_name_not_empty"),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name="fk_tags_owner_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name="fk_tags_created_by_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tags"),
    )
    op.create_index(
        "uq_tags_owner_name_lower",
        "tags",
        ["owner_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_index("ix_tags_owner", "tags", ["owner_id"])

    op.create_table(
        "file_tags",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tag_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["files.id"],
            name="fk_file_tags_file_id_files",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["tags.id"],
            name="fk_file_tags_tag_id_tags",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name="fk_file_tags_created_by_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_file_tags"),
        sa.UniqueConstraint("file_id", "tag_id", name="uq_file_tags_file_tag"),
    )
    op.create_index("ix_file_tags_tag_file", "file_tags", ["tag_id", "file_id"])

    op.create_table(
        "activities",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name="fk_activities_owner_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_activities"),
    )
    op.create_index(
        "ix_activities_owner_created",
        "activities",
        ["owner_id", "created_at"],
    )
    op.create_index(
        "ix_activities_resource",
        "activities",
        ["owner_id", "resource_type", "resource_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_activities_resource", table_name="activities")
    op.drop_index("ix_activities_owner_created", table_name="activities")
    op.drop_table("activities")

    op.drop_index("ix_file_tags_tag_file", table_name="file_tags")
    op.drop_table("file_tags")

    op.drop_index("ix_tags_owner", table_name="tags")
    op.drop_index("uq_tags_owner_name_lower", table_name="tags")
    op.drop_table("tags")

    op.drop_index("ix_multipart_uploads_expiry", table_name="multipart_uploads")
    op.drop_index("ix_multipart_uploads_owner_status", table_name="multipart_uploads")
    op.drop_table("multipart_uploads")

    op.drop_index("ix_file_versions_file_number", table_name="file_versions")
    op.drop_table("file_versions")
