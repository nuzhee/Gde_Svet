"""Pydantic-схемы API."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Utility = Literal["electricity", "water", "heating", "gas"]
Kind = Literal["planned", "emergency"]
Status = Literal["planned", "active", "finished"]
Precision = Literal["house", "street", "area"]


class MapPoint(BaseModel):
    name: str
    lat: float
    lon: float
    precision: Precision


class OutageOut(BaseModel):
    id: int
    utility: Utility
    kind: Kind
    status: Status
    area: str | None
    area_raw: str
    lat: float | None = None
    lon: float | None = None
    precision: Precision | None = None
    map_points: list[MapPoint] = Field(default_factory=list)
    starts_at: datetime
    ends_at: datetime | None
    date_only: bool = False
    reason: str | None
    source_url: str | None


class OutageDetail(OutageOut):
    raw_text: str


class SubscriptionIn(BaseModel):
    area: str = Field(min_length=1, max_length=128)


class SubscriptionOut(BaseModel):
    area: str | None


class BotNotification(BaseModel):
    chat_id: int
    outage: OutageOut


class NotificationAck(BaseModel):
    chat_id: int = Field(gt=0, le=2**63 - 1)
    outage_id: int = Field(gt=0, le=2**31 - 1)


class AreaOut(BaseModel):
    name: str
    lat: float
    lon: float


class StatsOut(BaseModel):
    active: dict[str, int]
    planned: dict[str, int]
    announcements: dict[str, int]


class OutageCounts(BaseModel):
    total: int = 0
    active: int = 0
    planned: int = 0


class AnalyticsDay(BaseModel):
    date: str
    resources: dict[Utility, int] = Field(default_factory=dict)


class AnalyticsDuration(BaseModel):
    count: int = 0
    total_seconds: float = 0


class AnalyticsOut(BaseModel):
    from_date: str
    to_date: str
    resources: dict[Utility, OutageCounts]
    daily: list[AnalyticsDay]
    areas: dict[str, dict[Utility, int]]
    durations: dict[Utility, AnalyticsDuration]


class AnnouncementIn(BaseModel):
    text: str = Field(min_length=20, max_length=50_000)
    url: str | None = Field(default=None, max_length=1024)
    source: str = Field(default="manual", min_length=1, max_length=64)


class AnnouncementOut(BaseModel):
    id: int
    status: str
    error: str | None
    outages: list[OutageOut]
