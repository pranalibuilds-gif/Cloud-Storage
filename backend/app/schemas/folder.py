from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.file import FileMetadataResponse


class FolderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("Folder name must contain printable characters")
        return normalized


class FolderMetadataResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    parent_id: UUID | None
    is_starred: bool
    created_at: datetime
    updated_at: datetime


class FolderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    parent_id: UUID | None = None
    is_starred: bool | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or any(ord(char) < 32 for char in normalized):
            raise ValueError("Folder name must contain printable characters")
        return normalized

    @model_validator(mode="after")
    def require_a_change(self) -> Self:
        if (
            self.name is None
            and self.is_starred is None
            and "parent_id" not in self.model_fields_set
        ):
            raise ValueError("At least one folder field must be provided")
        return self


class FolderListingResponse(BaseModel):
    folder: FolderMetadataResponse | None
    breadcrumbs: list[FolderMetadataResponse]
    folders: list[FolderMetadataResponse]
    files: list[FileMetadataResponse]


class TrashContentsResponse(BaseModel):
    folders: list[FolderMetadataResponse]
    files: list[FileMetadataResponse]


class TrashDeleteResponse(BaseModel):
    deleted_files: int
    deleted_folders: int


FolderSortField = Literal["name", "created_at", "updated_at"]
SortOrder = Literal["asc", "desc"]
