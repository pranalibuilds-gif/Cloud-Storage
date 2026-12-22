from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TagCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Tag name cannot be empty")
        return normalized


class TagUpdateRequest(TagCreateRequest):
    pass


class TagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    name: str
    created_by_id: UUID
    created_at: datetime


class FileTagRequest(BaseModel):
    tag_id: UUID


class TaggedFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    owner_id: UUID
    folder_id: UUID | None
    mime_type: str
    size_bytes: int
    status: str
