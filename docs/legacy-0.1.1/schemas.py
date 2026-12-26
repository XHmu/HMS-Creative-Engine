from pydantic import BaseModel, Field
from typing import Literal
EntityType = Literal["character", "profession", "skill", "equipment"]
SourceType = Literal["canon", "derived", "fanmade", "modified"]
CanonStatus = Literal["verified", "inferred", "proposed", "disputed", "deprecated"]
class EntityCreate(BaseModel):
    id: str = Field(min_length=2, max_length=64)
    entity_type: EntityType
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    source_type: SourceType = "fanmade"
    canon_status: CanonStatus = "proposed"
class EntityUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    source_type: SourceType | None = None
    canon_status: CanonStatus | None = None
class EntityOut(BaseModel):
    id: str
    entity_type: str
    name: str
    description: str | None
    source_type: str
    canon_status: str
    status: str
    current_version: int
    class Config:
        from_attributes = True
class SourceCreate(BaseModel):
    id: str
    source_type: str = "canon"
    title: str
    chapter_number: int | None = None
    chapter_title: str | None = None
    location: str | None = None
    quote: str | None = None
    notes: str | None = None
