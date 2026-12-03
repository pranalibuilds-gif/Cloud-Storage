from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

SearchCategory = Literal["image", "pdf", "video", "audio", "document", "other"]
SearchSortField = Literal["name", "updated_at", "size_bytes"]
SortOrder = Literal["asc", "desc"]


class SearchItem(BaseModel):
    resource_type: Literal["file", "folder"]
    id: UUID
    name: str
    owner_id: UUID
    updated_at: datetime
    is_starred: bool
    mime_type: str | None
    size_bytes: int | None
    parent_id: UUID | None
    folder_id: UUID | None


class SearchResponse(BaseModel):
    items: list[SearchItem]
    total: int
    limit: int
    offset: int
