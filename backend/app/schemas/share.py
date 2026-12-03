from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

ResourceType = Literal["file", "folder"]
ShareRole = Literal["viewer", "editor"]


class ShareCreateRequest(BaseModel):
    resource_type: ResourceType
    resource_id: UUID
    target_email: EmailStr
    role: ShareRole

    @field_validator("target_email", mode="before")
    @classmethod
    def normalize_target_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class ShareResponse(BaseModel):
    id: UUID
    resource_type: ResourceType
    resource_id: UUID
    shared_with_id: UUID
    shared_with_email: EmailStr
    role: ShareRole
    created_at: datetime


class SharedResourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resource_type: ResourceType
    resource_id: UUID
    name: str
    role: ShareRole
    owner_id: UUID
    owner_email: EmailStr
    parent_id: UUID | None = None
    folder_id: UUID | None = None
    mime_type: str | None = None
    size_bytes: int | None = None


class SharedWithMeResponse(BaseModel):
    items: list[SharedResourceResponse]


class ShareListResponse(BaseModel):
    items: list[ShareResponse]
