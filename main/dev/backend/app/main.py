"""FastAPI: API отключений, раздача фронтенда, фоновый сбор."""
import asyncio
import logging
import secrets
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date as date_type
from datetime import datetime, time, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, func, literal, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, joinedload

from pipeline.collector import add_announcement, background_loop, pipeline_lock, process_one, run_pipeline
from pipeline.schemas import CollectResult

from . import areas
from .config import ADMIN_TOKEN, COLLECT_INTERVAL_MIN, FRONTEND_DIR, LLM_API_KEY, LLM_MODEL, OPEN_ENDED_HOURS, TZ
from .db import SessionLocal, get_db, init_db
from .models import Announcement, BotOutageSeen, BotSubscription, Outage
from .schemas import (
    AnalyticsDay,
    AnalyticsDuration,
    AnalyticsOut,
    AnnouncementIn,
    AnnouncementOut,
    AreaOut,
    BotNotification,
    NotificationAck,
    OutageCounts,
    OutageDetail,
    OutageOut,
    StatsOut,
    Status,
    SubscriptionIn,
    SubscriptionOut,
    Utility,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("gdesvet")

UTILITIES = ("electricity", "water", "heating", "gas")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = None
    if COLLECT_INTERVAL_MIN > 0:
        task = asyncio.create_task(background_loop())
    else:
        log.info("Фоновый сбор выключён (COLLECT_INTERVAL_MIN <= 0)")
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="GdeSvet", lifespan=lifespan)


def require_admin(x_admin_token: str | None = Header(None)) -> None:
    ok = bool(ADMIN_TOKEN) and secrets.compare_digest((x_admin_token or "").encode(), ADMIN_TOKEN.encode())
    if not ok:
        raise HTTPException(403, "Нужен заголовок X-Admin-Token")


def _as_utc(value: datetime) -> datetime:
    # SQLite не сохраняет часовой пояс; в БД все даты записываются как UTC.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def effective_end(o: Outage) -> datetime:
    start = _as_utc(o.starts_at)
    return _as_utc(o.ends_at) if o.ends_at else start + timedelta(hours=OPEN_ENDED_HOURS)


def status_of(o: Outage, now: datetime) -> Status:
    start = _as_utc(o.starts_at)
    now = _as_utc(now)
    # Для date_only период охватывает полные календарные дни без точных часов.
    if now < start:
        return "planned"
    return "active" if now < effective_end(o) else "finished"


def to_out(o: Outage, now: datetime) -> OutageOut:
    return OutageOut(
        id=o.id,
        utility=o.utility,
        kind=o.kind,
        status=status_of(o, now),
        area=o.area,
        area_raw=o.area_raw,
        lat=o.lat,
        lon=o.lon,
        precision=o.precision,
        map_points=o.map_points or [],
        starts_at=_as_utc(o.starts_at).astimezone(TZ),
        ends_at=_as_utc(o.ends_at).astimezone(TZ) if o.ends_at else None,
        date_only=o.date_only,
        reason=o.reason,
        source_url=o.announcement.url,
    )


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "time": datetime.now(TZ).isoformat()}


@app.get("/api/areas", response_model=list[AreaOut])
def get_areas() -> list[AreaOut]:
    return areas.AREAS


@app.get("/api/outages", response_model=list[OutageOut])
def list_outages(
    utility: Utility | None = None,
    area: str | None = None,
    date: date_type | None = Query(None, description="YYYY-MM-DD"),
    days: int = Query(1, ge=1, le=7, description="Количество дней начиная с date"),
    active: bool = False,
    db: Session = Depends(get_db),
) -> list[OutageOut]:
    now = datetime.now(timezone.utc)
    q = select(Outage).options(joinedload(Outage.announcement)).order_by(Outage.starts_at, Outage.id)
    if utility:
        q = q.where(Outage.utility == utility)
    if area:
        canonical_area = areas.find(area)
        q = q.where(Outage.area == (canonical_area or area))
    if days > 1 and date is None:
        raise HTTPException(422, "Укажите начальную дату для интервала")
    if date:
        if date > date_type.max - timedelta(days=days) or date == date_type.min:
            raise HTTPException(422, "Дата вне поддерживаемого диапазона")
        day_start = datetime.combine(date, time.min, tzinfo=TZ)
        day_end = day_start + timedelta(days=days)
        # Длительное отключение могло начаться раньше выбранного дня.
        q = q.where(Outage.starts_at < day_end)
    result = []
    for o in db.scalars(q):
        st = status_of(o, now)
        if date:
            if not (_as_utc(o.starts_at) < day_end.astimezone(timezone.utc)
                    and effective_end(o) > day_start.astimezone(timezone.utc)):
                continue
        elif not active and st != "active" and _as_utc(o.starts_at) < now - timedelta(days=7):
            continue
        if active and st != "active":
            continue
        if not date and not active and st == "finished":
            continue
        result.append(to_out(o, now))
    return result


@app.get("/api/outages/{outage_id}", response_model=OutageDetail)
def get_outage(outage_id: int, db: Session = Depends(get_db)) -> OutageDetail:
    o = db.scalar(select(Outage).options(joinedload(Outage.announcement)).where(Outage.id == outage_id))
    if o is None:
        raise HTTPException(404, "Отключение не найдено")
    now = datetime.now(timezone.utc)
    return OutageDetail(**to_out(o, now).model_dump(), raw_text=o.announcement.raw_text)


@app.get("/api/stats", response_model=StatsOut)
def get_stats(db: Session = Depends(get_db)) -> StatsOut:
    now = datetime.now(timezone.utc)
    active = dict.fromkeys(UTILITIES, 0)
    planned = dict.fromkeys(UTILITIES, 0)
    for o in db.scalars(select(Outage)):
        st = status_of(o, now)
        if st == "active":
            active[o.utility] += 1
        elif st == "planned" and _as_utc(o.starts_at) >= now - timedelta(days=7):
            planned[o.utility] += 1
    ann = dict.fromkeys(("new", "processed", "error"), 0)
    for status, n in db.execute(select(Announcement.status, func.count()).group_by(Announcement.status)):
        ann[status] = n
    return StatsOut(active=active, planned=planned, announcements=ann)


@app.get("/api/analytics", response_model=AnalyticsOut)
def get_analytics(
    days: int = Query(7, ge=7, le=30),
    db: Session = Depends(get_db),
) -> AnalyticsOut:
    now = datetime.now(TZ)
    first_day = now.date() - timedelta(days=days - 1)
    period_start = datetime.combine(first_day, time.min, tzinfo=TZ).astimezone(timezone.utc)
    period_end = period_start + timedelta(days=days)
    counts = {utility: OutageCounts() for utility in UTILITIES}
    daily = [AnalyticsDay(date=(first_day + timedelta(days=i)).isoformat()) for i in range(days)]
    area_counts: dict[str, dict[Utility, int]] = defaultdict(dict)
    durations = {utility: AnalyticsDuration() for utility in UTILITIES}
    rows = db.execute(
        select(Outage, Announcement.source).join(Outage.announcement).where(
            Announcement.source.in_(("nesk", "bishkek", "gazprom")),
            (Outage.starts_at >= period_start)
            | (Outage.ends_at > period_start)
            | (Outage.ends_at.is_(None) & (Outage.starts_at > period_start - timedelta(hours=OPEN_ENDED_HOURS))),
        )
    )
    events = defaultdict(list)
    for outage, source in rows:
        # В графиках НЭСК каждая строка самостоятельна, у новостей может быть несколько адресов.
        event = outage.id if source == "nesk" else (
            outage.announcement_id, outage.utility, outage.kind,
            _as_utc(outage.starts_at), effective_end(outage), outage.reason,
        )
        events[event].append(outage)

    for locations in events.values():
        outage = locations[0]
        utility = outage.utility
        resource = counts[utility]
        status = status_of(outage, now)
        if status == "active":
            resource.active += 1
        elif status == "planned":
            resource.planned += 1

        start = _as_utc(outage.starts_at)
        end = effective_end(outage)
        if start >= period_end or end <= period_start or end <= start:
            continue
        resource.total += 1

        first_index = max(0, (start - period_start).days)
        last_index = min(days - 1, (end - period_start - timedelta.resolution).days)
        for index in range(first_index, last_index + 1):
            day_counts = daily[index].resources
            day_counts[utility] = day_counts.get(utility, 0) + 1

        event_areas = {location.area or areas.find_location(location.area_raw) for location in locations}
        for area in event_areas - {None}:
            per_utility = area_counts[area]
            per_utility[utility] = per_utility.get(utility, 0) + 1

        if any(location.ends_at is not None and not location.date_only for location in locations):
            duration = durations[utility]
            duration.count += 1
            duration.total_seconds += (end - start).total_seconds()

    return AnalyticsOut(
        from_date=first_day.isoformat(), to_date=now.date().isoformat(), resources=counts,
        daily=daily, areas=area_counts, durations=durations,
    )


@app.post("/api/collect", response_model=CollectResult, dependencies=[Depends(require_admin)])
async def collect_now(retry_errors: bool = False) -> CollectResult:
    async with pipeline_lock:
        return await asyncio.to_thread(run_pipeline, retry_errors)


def _add_and_process(body: AnnouncementIn) -> AnnouncementOut | None:
    with SessionLocal() as db:
        ann = add_announcement(db, body.source, body.url, body.text)
        if ann is None:
            return None
        if LLM_API_KEY and LLM_MODEL:
            process_one(db, ann)
        now = datetime.now(timezone.utc)
        outages = [to_out(o, now) for o in ann.outages] if ann.status == "processed" else []
        return AnnouncementOut(id=ann.id, status=ann.status, error=ann.error, outages=outages)


@app.post("/api/announcements", response_model=AnnouncementOut, dependencies=[Depends(require_admin)])
async def add_manual_announcement(body: AnnouncementIn) -> AnnouncementOut:
    async with pipeline_lock:
        result = await asyncio.to_thread(_add_and_process, body)
    if result is None:
        raise HTTPException(409, "Такое объявление уже есть")
    return result


bot_api = APIRouter(prefix="/api/bot", dependencies=[Depends(require_admin)])
TelegramChat = Annotated[int, Path(gt=0, le=2**63 - 1)]


def bot_insert(db: Session, model):
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    return insert(model)


def mark_outages_seen(db: Session, chat_id: int, outages):
    rows = outages.with_only_columns(literal(chat_id), Outage.id)
    insert = bot_insert(db, BotOutageSeen).from_select(["chat_id", "outage_id"], rows)
    db.execute(insert.on_conflict_do_nothing(index_elements=["chat_id", "outage_id"]))


@bot_api.get("/subscriptions/{chat_id}", response_model=SubscriptionOut)
def bot_subscription(chat_id: TelegramChat, db: Session = Depends(get_db)) -> SubscriptionOut:
    subscription = db.get(BotSubscription, chat_id)
    return SubscriptionOut(area=subscription.area if subscription else None)


@bot_api.put("/subscriptions/{chat_id}", status_code=204)
def bot_subscribe(chat_id: TelegramChat, body: SubscriptionIn, db: Session = Depends(get_db)) -> None:
    area = areas.find(body.area)
    if area is None:
        raise HTTPException(422, "Неизвестный район")

    insert = bot_insert(db, BotSubscription).values(chat_id=chat_id, area=area)
    change = insert.on_conflict_do_update(
        index_elements=["chat_id"],
        set_={"area": area},
        where=BotSubscription.area != area,
    ).returning(BotSubscription.chat_id)
    if db.scalar(change) is not None:
        mark_outages_seen(db, chat_id, select(Outage.id).where(Outage.area == area))
    db.commit()


@bot_api.delete("/subscriptions/{chat_id}", status_code=204)
def bot_unsubscribe(chat_id: TelegramChat, db: Session = Depends(get_db)) -> None:
    db.execute(delete(BotSubscription).where(BotSubscription.chat_id == chat_id))
    db.commit()


@bot_api.get("/notifications/pending", response_model=list[BotNotification])
def bot_pending(db: Session = Depends(get_db)) -> list[BotNotification]:
    seen = select(BotOutageSeen.outage_id).where(
        BotOutageSeen.chat_id == BotSubscription.chat_id,
        BotOutageSeen.outage_id == Outage.id,
    ).exists()
    query = (
        select(BotSubscription.chat_id, Outage)
        .join(Outage, Outage.area == BotSubscription.area)
        .where(~seen)
        .options(joinedload(Outage.announcement))
        .order_by(Outage.id, BotSubscription.chat_id)
    )
    now = datetime.now(timezone.utc)
    return [
        BotNotification(chat_id=chat_id, outage=to_out(outage, now))
        for chat_id, outage in db.execute(query)
        if status_of(outage, now) != "finished"
    ]


@bot_api.post("/notifications/ack", status_code=204)
def bot_ack(body: NotificationAck, db: Session = Depends(get_db)) -> None:
    # При обновлении графика событие может исчезнуть между отправкой и подтверждением.
    outage = select(Outage.id).where(Outage.id == body.outage_id).with_for_update(read=True, key_share=True)
    mark_outages_seen(db, body.chat_id, outage)
    db.commit()


app.include_router(bot_api)

# последней строкой, чтобы не перекрыть /api
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
