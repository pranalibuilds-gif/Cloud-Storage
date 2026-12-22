from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MultipartInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=100_000_000)
    folder_id: UUID | None = None

    @field_validator("filename")
    @classmethod
    def normalize_filename(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("Filename with printable characters is required")
        return normalized

    @field_validator("mime_type")
    @classmethod
    def normalize_mime_type(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("MIME type cannot be empty")
        return normalized


class MultipartFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    mime_type: str
    size_bytes: int
    folder_id: UUID | None
    status: str


class MultipartInitResponse(BaseModel):
    upload_id: str
    file: MultipartFileResponse
    expires_at: datetime


class MultipartPartURLRequest(BaseModel):
    part_number: int = Field(ge=1, le=10_000)


class MultipartPartURLResponse(BaseModel):
    url: str
    expires_in: int


class MultipartCompletedPart(BaseModel):
    part_number: int = Field(alias="PartNumber", ge=1, le=10_000)
    etag: str = Field(alias="ETag", min_length=1)

    model_config = ConfigDict(populate_by_name=True)


class MultipartCompleteRequest(BaseModel):
    parts: list[MultipartCompletedPart] = Field(min_length=1)


class MultipartCompleteResponse(BaseModel):
    file: MultipartFileResponse
