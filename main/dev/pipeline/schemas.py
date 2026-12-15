"""Схемы ответа LLM и результата сбора."""
from datetime import datetime

from pydantic import BaseModel, field_validator, model_validator

from backend.app.config import TZ
from backend.app.schemas import Kind, Utility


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


class CollectResult(BaseModel):
    collected: int
    processed: int
    errors: int
