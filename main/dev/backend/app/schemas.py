"""Pydantic-схемы API."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Utility = Literal["electricity", "water", "heating", "gas"]
Kind = Literal["planned", "emergency"]
Status = Literal["planned", "active", "finished"]


class OutageOut(BaseModel):
    id: int
    utility: Utility
    kind: Kind
    status: Status
    area: str | None
    area_raw: str
    starts_at: datetime
    ends_at: datetime | None
    date_only: bool = False
    reason: str | None
    source_url: str | None


class OutageDetail(OutageOut):
    raw_text: str


class AreaOut(BaseModel):
    name: str
    lat: float
    lon: float


class StatsOut(BaseModel):
    active: dict[str, int]
    planned: dict[str, int]
    announcements: dict[str, int]


class AnnouncementIn(BaseModel):
    text: str = Field(min_length=20)
    url: str | None = None
    source: str = "manual"


class AnnouncementOut(BaseModel):
    id: int
    status: str
    error: str | None
    outages: list[OutageOut]
