from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class FileInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    folder_id: UUID | None = None

    @field_validator("filename")
    @classmethod
    def normalize_filename(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("Filename must contain printable characters")
        return normalized

    @field_validator("mime_type")
    @classmethod
    def normalize_mime_type(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("MIME type cannot be empty")
        return normalized


class FileMetadataResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    mime_type: str
    size_bytes: int
    folder_id: UUID | None
    status: str
    is_starred: bool
    created_at: datetime
    updated_at: datetime


class UploadInitResponse(BaseModel):
    file: FileMetadataResponse
    upload_url: str
    expires_at: datetime


class CompleteUploadResponse(BaseModel):
    file: FileMetadataResponse


class FileAccessResponse(BaseModel):
    url: str
    expires_in: int


class FilePreviewResponse(FileAccessResponse):
    previewable: bool


class FileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_starred: bool | None = None
    folder_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("Filename must contain printable characters")
        return normalized

    @model_validator(mode="after")
    def require_a_change(self):
        if (
            self.name is None
            and self.is_starred is None
            and "folder_id" not in self.model_fields_set
        ):
            raise ValueError("At least one file field must be provided")
        return self
