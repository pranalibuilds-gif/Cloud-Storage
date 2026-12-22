from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.orm import configure_mappers

from app.core.config import DEFAULT_QUOTA_BYTES, MAX_FILE_SIZE_BYTES, Settings
from app.db.base import Base
from app.models import (
    Activity,
    File,
    FileTag,
    FileVersion,
    Folder,
    LinkShare,
    MultipartUpload,
    RefreshToken,
    Share,
    Tag,
    User,
)


def test_phase1_models_are_registered_with_expected_tables() -> None:
    configure_mappers()
    assert set(Base.metadata.tables) == {
        "users",
        "refresh_tokens",
        "folders",
        "files",
        "shares",
        "link_shares",
        "file_versions",
        "multipart_uploads",
        "tags",
        "file_tags",
        "activities",
    }
    assert all(
        model.__table__.metadata is Base.metadata
        for model in (
            User,
            RefreshToken,
            Folder,
            File,
            Share,
            LinkShare,
            FileVersion,
            MultipartUpload,
            Tag,
            FileTag,
            Activity,
        )
    )


def test_domain_constraints_and_pending_upload_index_are_present() -> None:
    assert any(
        isinstance(constraint, UniqueConstraint)
        and {column.name for column in constraint.columns}
        == {"resource_type", "resource_id", "shared_with_id"}
        for constraint in Share.__table__.constraints
    )
    assert any(isinstance(item, CheckConstraint) for item in File.__table__.constraints)
    pending_index = next(
        index for index in File.__table__.indexes if index.name == "ix_files_pending_expiration"
    )
    assert str(pending_index.dialect_options["postgresql"]["where"]) == "status = 'pending'"


def test_v2_schema_constraints_indexes_and_redaction_are_present() -> None:
    assert any(
        {column.name for column in constraint.columns} == {"file_id", "version_number"}
        for constraint in FileVersion.__table__.constraints
    )
    assert any(
        {column.name for column in constraint.columns} == {"file_id", "tag_id"}
        for constraint in FileTag.__table__.constraints
    )
    assert any(index.name == "ix_activities_owner_created" for index in Activity.__table__.indexes)
    assert any(
        index.name == "ix_multipart_uploads_expiry" for index in MultipartUpload.__table__.indexes
    )
    assert any(index.name == "ix_file_tags_tag_file" for index in FileTag.__table__.indexes)

    activity_columns = {column.name for column in Activity.__table__.columns}
    assert "ip_address" not in activity_columns
    assert "user_agent" not in activity_columns
    assert "metadata" in activity_columns


def test_settings_validate_required_secrets_and_phase1_limits() -> None:
    settings = Settings(
        _env_file=None,
        jwt_access_secret="a" * 32,
        jwt_refresh_secret="b" * 32,
    )
    assert settings.max_file_size_bytes == MAX_FILE_SIZE_BYTES
    assert settings.default_quota_bytes == DEFAULT_QUOTA_BYTES
