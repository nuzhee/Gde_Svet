"""Pydantic-схемы: ответ LLM и ответы API."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import TZ

Utility = Literal["electricity", "water", "heating", "gas"]
Kind = Literal["planned", "emergency"]
Status = Literal["planned", "active", "finished"]


class ParsedOutage(BaseModel):
    utility: Utility
    kind: Kind = "planned"
    starts_at: datetime
    ends_at: datetime | None = None
    reason: str | None = None
    areas: list[str] = []

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _add_tz(cls, v: datetime | None) -> datetime | None:
        # LLM часто отдаёт местное время без зоны
        if v is not None and v.tzinfo is None:
            return v.replace(tzinfo=TZ)
        return v

    @field_validator("areas", mode="before")
    @classmethod
    def _clean_areas(cls, v: object) -> object:
        if isinstance(v, list):
            return [s.strip() for s in v if isinstance(s, str) and s.strip()]
        return v

    @model_validator(mode="after")
    def _check_end(self) -> "ParsedOutage":
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            self.ends_at = None
        return self


class ParsedAnnouncement(BaseModel):
    outages: list[ParsedOutage] = []


class OutageOut(BaseModel):
    id: int
    utility: Utility
    kind: Kind
    status: Status
    area: str | None
    area_raw: str
    starts_at: datetime
    ends_at: datetime | None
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


class CollectResult(BaseModel):
    collected: int
    processed: int
    errors: int


class AnnouncementOut(BaseModel):
    id: int
    status: str
    error: str | None
    outages: list[OutageOut]
