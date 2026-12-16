"""FastAPI: API отключений, раздача фронтенда, фоновый сбор."""
import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import date as date_type
from datetime import datetime, time, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from pipeline.collector import add_announcement, background_loop, pipeline_lock, process_one, run_pipeline
from pipeline.schemas import CollectResult

from . import areas
from .config import ADMIN_TOKEN, COLLECT_INTERVAL_MIN, FRONTEND_DIR, LLM_API_KEY, LLM_MODEL, OPEN_ENDED_HOURS, TZ
from .db import SessionLocal, get_db, init_db
from .models import Announcement, Outage
from .schemas import (
    AnnouncementIn,
    AnnouncementOut,
    AreaOut,
    OutageDetail,
    OutageOut,
    StatsOut,
    Status,
    Utility,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("gdesvet")

UTILITIES = ("electricity", "water", "heating", "gas")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = None
    if COLLECT_INTERVAL_MIN > 0 and LLM_API_KEY and LLM_MODEL:
        task = asyncio.create_task(background_loop())
    else:
        log.info("Фоновый сбор выключен: проверьте COLLECT_INTERVAL_MIN, LLM_API_KEY и LLM_MODEL")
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
    if date:
        day_start = datetime.combine(date, time.min, tzinfo=TZ)
        day_end = day_start + timedelta(days=1)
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


# последней строкой, чтобы не перекрыть /api
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
