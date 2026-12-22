from uuid import UUID

from pydantic import BaseModel, Field


class QuotaSummaryResponse(BaseModel):
    user_id: UUID
    used_bytes: int
    quota_limit_bytes: int
    available_bytes: int
    tier: str


class QuotaUpdateRequest(BaseModel):
    quota_limit_bytes: int = Field(ge=0)
