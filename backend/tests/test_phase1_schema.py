from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.orm import configure_mappers

from app.core.config import DEFAULT_QUOTA_BYTES, MAX_FILE_SIZE_BYTES, Settings
from app.db.base import Base
from app.models import File, Folder, LinkShare, RefreshToken, Share, User


def test_phase1_models_are_registered_with_expected_tables() -> None:
    configure_mappers()
    assert set(Base.metadata.tables) == {
        "users",
        "refresh_tokens",
        "folders",
        "files",
        "shares",
        "link_shares",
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


def test_settings_validate_required_secrets_and_phase1_limits() -> None:
    settings = Settings(
        _env_file=None,
        jwt_access_secret="a" * 32,
        jwt_refresh_secret="b" * 32,
    )
    assert settings.max_file_size_bytes == MAX_FILE_SIZE_BYTES
    assert settings.default_quota_bytes == DEFAULT_QUOTA_BYTES
