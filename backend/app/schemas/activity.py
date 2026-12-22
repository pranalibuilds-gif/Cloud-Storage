from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    owner_id: UUID
    actor_type: Literal["user", "system", "public_visitor"]
    actor_id: UUID | None
    action: str
    resource_type: str
    resource_id: UUID | None
    metadata_json: dict[str, object] = Field(alias="metadata")
    created_at: datetime
