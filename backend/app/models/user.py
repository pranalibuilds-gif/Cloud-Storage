from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.core.config import DEFAULT_QUOTA_BYTES
from app.db.base import Base
from app.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from app.models.refresh_token import RefreshToken


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("oauth_provider", "oauth_sub", name="oauth_identity"),
        CheckConstraint(
            "(oauth_provider IS NULL AND oauth_sub IS NULL) OR "
            "(oauth_provider IS NOT NULL AND oauth_sub IS NOT NULL)",
            name="oauth_identity_pair",
        ),
        CheckConstraint("quota_limit_bytes >= 0", name="nonnegative_quota"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    oauth_provider: Mapped[str | None] = mapped_column(String(32))
    oauth_sub: Mapped[str | None] = mapped_column(String(255))
    full_name: Mapped[str | None] = mapped_column(String(255))
    quota_limit_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=DEFAULT_QUOTA_BYTES,
        server_default=str(DEFAULT_QUOTA_BYTES),
    )

    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(back_populates="user")


Index("uq_users_email_lower", func.lower(User.email), unique=True)
