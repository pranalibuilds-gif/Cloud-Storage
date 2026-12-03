from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.file import FileMetadataResponse
from app.schemas.folder import FolderMetadataResponse

ResourceType = Literal["file", "folder"]


class PublicLinkCreateRequest(BaseModel):
    resource_type: ResourceType
    resource_id: UUID
    password: str | None = Field(default=None, min_length=8, max_length=256)
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def require_future_timezone_aware_expiry(
        cls,
        value: datetime | None,
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Expiration timestamp must include a timezone")
        if value <= datetime.now(UTC):
            raise ValueError("Expiration timestamp must be in the future")
        return value


class PublicLinkResponse(BaseModel):
    id: UUID
    resource_type: ResourceType
    resource_id: UUID
    resource_name: str
    public_url: str
    expires_at: datetime | None
    created_at: datetime


class PublicLinkSummary(BaseModel):
    id: UUID
    resource_type: ResourceType
    resource_id: UUID
    resource_name: str
    has_password: bool
    expires_at: datetime | None
    created_at: datetime


class PublicLinkListResponse(BaseModel):
    items: list[PublicLinkSummary]


class PublicPasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class PublicPasswordResponse(BaseModel):
    verified: bool


class PublicResourceResponse(BaseModel):
    requires_password: bool
    resource_type: ResourceType
    resource_name: str
    file: FileMetadataResponse | None = None
    folder: FolderMetadataResponse | None = None
    breadcrumbs: list[FolderMetadataResponse] = Field(default_factory=list)
    folders: list[FolderMetadataResponse] = Field(default_factory=list)
    files: list[FileMetadataResponse] = Field(default_factory=list)
