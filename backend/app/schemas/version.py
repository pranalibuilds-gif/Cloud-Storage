from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class VersionInitRequest(BaseModel):
    size_bytes: int = Field(gt=0)
    mime_type: str = Field(min_length=1, max_length=255)

    @field_validator("mime_type")
    @classmethod
    def normalize_mime_type(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("MIME type cannot be empty")
        return normalized


class FileVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_id: UUID
    version_number: int
    size_bytes: int
    mime_type: str
    created_by_id: UUID
    created_at: datetime


class VersionInitResponse(BaseModel):
    version_id: UUID
    upload_url: str
    expires_at: datetime


class VersionAccessResponse(BaseModel):
    url: str
    expires_in: int
