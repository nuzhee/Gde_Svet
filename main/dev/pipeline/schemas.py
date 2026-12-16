"""Схемы ответа LLM и результата сбора."""
import re
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.app.config import TZ
from backend.app.schemas import Kind, Utility

DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")


class ParsedLocation(BaseModel):
    name: str = Field(min_length=1)
    area: str | None = None


class ParsedOutage(BaseModel):
    utility: Utility
    kind: Kind = "planned"
    starts_at: datetime
    ends_at: datetime | None = None
    reason: str | None = None
    areas: list[str] = Field(default_factory=list)
    locations: list[ParsedLocation] = Field(default_factory=list)
    date_only: bool = False

    @model_validator(mode="before")
    @classmethod
    def _expand_date_range(cls, values: object) -> object:
        if not isinstance(values, dict):
            return values
        start = values.get("starts_at")
        end = values.get("ends_at")
        end_is_date = isinstance(end, str) and DATE_ONLY.fullmatch(end) is not None
        if not isinstance(start, str) or not DATE_ONLY.fullmatch(start):
            if end_is_date:
                raise ValueError("Для интервала с часами укажите часы окончания или null")
            return values
        first_day = date.fromisoformat(start)
        if end is not None and not end_is_date:
            raise ValueError("Для диапазона без часов укажите дату окончания в формате YYYY-MM-DD")
        last_day = date.fromisoformat(end) if end is not None else first_day
        if last_day < first_day:
            raise ValueError("Дата окончания раньше даты начала")
        if last_day == date.max:
            raise ValueError("Дата окончания выходит за допустимый диапазон")
        return {
            **values,
            "starts_at": datetime.combine(first_day, time.min, tzinfo=TZ),
            "ends_at": datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=TZ),
            "date_only": True,
        }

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
            raise ValueError("Окончание отключения должно быть позже начала")
        return self


class ParsedAnnouncement(BaseModel):
    outages: list[ParsedOutage]


class CollectResult(BaseModel):
    collected: int
    processed: int
    errors: int
