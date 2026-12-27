"""Pipeline: сбор объявлений -> LLM -> запись отключений в БД."""
import argparse
import asyncio
import hashlib
import json
import logging
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import httpx

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app import areas
from backend.app.config import (
    COLLECT_INTERVAL_MIN, LLM_API_KEY, LLM_MODEL, OPEN_ENDED_HOURS, OUTAGE_NOTICE_URLS,
    TZ, YANDEX_GEOCODER_KEY,
)
from backend.app.db import SessionLocal, init_db
from backend.app.geocoder import Geocoder
from backend.app.models import Announcement, Outage

from .ai import AIError, TRANSIENT_STATUSES, parse_announcement
from .nesk import INDEX, parse_nesk_schedule, schedule_links
from .schemas import CollectResult, ParsedAnnouncement
from .sources import SOURCES, fetch_notice, fetch_source, make_client

log = logging.getLogger(__name__)

BATCH_SIZE = 20
GEOCODE_RETRY_MIN = 15

# Ручной и фоновый сбор используют общую блокировку.
pipeline_lock = asyncio.Lock()


def text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.lower().split()).encode("utf-8")).hexdigest()


def add_announcement(db: Session, source: str, url: str | None, text: str) -> Announcement | None:
    h = text_hash(text)
    if db.scalar(select(Announcement.id).where(Announcement.text_hash == h)) is not None:
        return None
    ann = Announcement(source=source, url=url, raw_text=text, text_hash=h, status="new")
    db.add(ann)
    try:
        db.commit()
    except IntegrityError:
        # гонка: такой же текст успели записать параллельно
        db.rollback()
        return None
    return ann


def schedule_outage_key(outage: Outage) -> tuple:
    start = outage.starts_at
    end = outage.ends_at
    return (
        outage.area_raw,
        start if start.tzinfo else start.replace(tzinfo=TZ),
        end if end is None or end.tzinfo else end.replace(tzinfo=TZ),
        outage.reason,
    )


def save_schedule(db: Session, url: str, events: list[dict], geocoder: Geocoder | None = None) -> bool:
    geocoder = geocoder or Geocoder()
    text = json.dumps(events, ensure_ascii=False, indent=2)
    # Хэш привязан к URL: разные графики НЭСК могут иметь одинаковый текст.
    digest = text_hash(f"nesk:{url}\n{text}")
    ann = db.scalar(select(Announcement).where(
        Announcement.source == "nesk", Announcement.url == url
    ).with_for_update())
    if ann and ann.text_hash == digest:
        return False
    if ann is None:
        ann = Announcement(
            source="nesk",
            url=url,
            raw_text=text,
            text_hash=digest,
            status="processed",
        )
        db.add(ann)
    else:
        ann.raw_text = text
        ann.text_hash = digest
        ann.status = "processed"
        ann.error = None
    # Сохраняем ID строк без изменений, чтобы повторно не уведомлять о них.
    previous = defaultdict(deque)
    for outage in ann.outages:
        previous[schedule_outage_key(outage)].append(outage)
    updated = []
    for row in events:
        outage = Outage(
            utility="electricity",
            kind="planned",
            area=areas.find_location(row["location"]),
            area_raw=row["location"][:256],
            starts_at=datetime.fromisoformat(row["starts_at"]),
            ends_at=datetime.fromisoformat(row["ends_at"]),
            reason=row["reason"][:512],
        )
        matches = previous[schedule_outage_key(outage)]
        if matches:
            existing = matches.popleft()
            existing.area = outage.area
            outage = existing
        if outage.geocode_checked_at is None or outage.geocode_pending:
            geocoder.apply(db, outage, row["location"])
        updated.append(outage)
    ann.outages = updated
    db.commit()
    return True


def collect_nesk(db: Session, client: httpx.Client) -> int:
    geocoder = Geocoder()
    links = schedule_links(client.get(INDEX).raise_for_status().text)
    if not links:
        log.warning("НЭСК: не найдены ссылки на графики")
    count = 0
    for url in links:
        try:
            html = client.get(url).raise_for_status().text
            if save_schedule(db, url, parse_nesk_schedule(html), geocoder):
                count += 1
        except (ValueError, httpx.HTTPError, IntegrityError) as error:
            db.rollback()
            log.warning("НЭСК: пропущен график %s: %s", url, error)
    return count


def collect(db: Session) -> int:
    known = set(db.scalars(select(Announcement.url).where(Announcement.url.is_not(None))))
    added = 0
    with make_client() as client:
        for url in OUTAGE_NOTICE_URLS:
            if url in known:
                continue
            try:
                item = fetch_notice(client, url)
            except (httpx.HTTPError, ImportError, ValueError) as error:
                log.warning("Не удалось загрузить объявление по прямой ссылке %s: %s", url, error)
                continue
            known.add(item.url)
            if add_announcement(db, item.source, item.url, item.text):
                added += 1
                log.info("Загружено объявление по прямой ссылке: %s", url)
        try:
            with httpx.Client(
                verify=False,
                headers=client.headers,
                timeout=client.timeout,
                follow_redirects=client.follow_redirects,
            ) as nesk_client:
                added += collect_nesk(db, nesk_client)
        except Exception as error:  # сбой одного источника не блокирует остальные
            db.rollback()
            log.exception("НЭСК: ошибка сбора графиков: %s", error)
        for source in SOURCES:
            try:
                items = fetch_source(client, source, known)
            except Exception as e:  # источник не должен ронять pipeline
                log.warning("Источник %s недоступен: %s", source.key, e)
                continue
            for item in items:
                if add_announcement(db, item.source, item.url, item.text):
                    added += 1
    return added


def save_outages(
    db: Session, ann: Announcement, parsed: ParsedAnnouncement, geocoder: Geocoder | None = None,
) -> int:
    geocoder = geocoder or Geocoder()
    ann.outages.clear()
    count = 0
    seen = set()
    for o in parsed.outages:
        locations = [(location.name.strip(), location.area) for location in o.locations if location.name.strip()]
        for name, area_name in locations or [(name, None) for name in o.areas or ["не указан"]]:
            area = areas.find(area_name) if area_name else areas.find_location(name)
            key = (o.utility, o.kind, o.starts_at, o.ends_at, name.casefold(), o.reason)
            if key in seen:
                continue
            seen.add(key)
            outage = Outage(
                utility=o.utility,
                kind=o.kind,
                area=area,
                area_raw=name[:256],
                starts_at=o.starts_at,
                ends_at=o.ends_at,
                date_only=o.date_only,
                reason=o.reason[:512] if o.reason else None,
            )
            geocoder.apply(db, outage, name)
            ann.outages.append(outage)
            count += 1
    return count


def process_one(db: Session, ann: Announcement, geocoder: Geocoder | None = None) -> bool:
    try:
        parsed = parse_announcement(ann.raw_text)
    except AIError as e:
        log.warning("Объявление %s (%s, %s) не разобрано: %s", ann.id, ann.source, ann.url, e)
        ann.status = "error"
        ann.error = str(e)
        db.commit()
        return False
    count = save_outages(db, ann, parsed, geocoder)
    announcement_id, source, url = ann.id, ann.source, ann.url
    ann.status = "processed"
    ann.error = None
    db.commit()
    log.info("Объявление %s (%s, %s): сохранено отключений %d", announcement_id, source, url, count)
    return True


def process_pending(db: Session, retry_errors: bool = False, *, retry_transient: bool = False) -> tuple[int, int]:
    if not (LLM_API_KEY and LLM_MODEL):
        # без ключа не помечаем объявления ошибочными — разберём, когда ключ появится
        log.warning("Не заданы LLM_API_KEY или LLM_MODEL — разбор пропущен")
        return 0, 0
    eligible = Announcement.status == "new"
    if retry_errors:
        eligible |= Announcement.status == "error"
    elif retry_transient:
        temporary = or_(
            Announcement.error.startswith("Ошибка сети при обращении к LLM:"),
            Announcement.error.startswith("LLM вернула статус 401:"),
            *(Announcement.error.startswith(f"LLM вернула статус {code}:") for code in TRANSIENT_STATUSES),
        )
        eligible |= (Announcement.status == "error") & temporary
    batch = db.scalars(
        select(Announcement).where(eligible)
        .order_by((Announcement.status == "new").desc(), Announcement.id).limit(BATCH_SIZE)
    ).all()
    geocoder = Geocoder()
    ok = errors = 0
    for ann in batch:
        if process_one(db, ann, geocoder):
            ok += 1
        else:
            errors += 1
            if ann.error and ann.error.startswith(("LLM вернула статус 401:", "LLM вернула статус 429:")):
                # При ошибке ключа или лимите приостанавливаем очередь.
                break
    return ok, errors


def run_pipeline(retry_errors: bool = False) -> CollectResult:
    with SessionLocal() as db:
        try:
            collected = collect(db)
        except Exception:
            log.exception("Сбор объявлений завершился ошибкой")
            db.rollback()
            collected = 0
        ok, errors = process_pending(db, retry_errors, retry_transient=True)
        if YANDEX_GEOCODER_KEY:
            geocode_missing_outages(db)
    return CollectResult(collected=collected, processed=ok, errors=errors)


def _retry_address(outage: Outage) -> str:
    if outage.geocode_address:
        return outage.geocode_address
    # Старые графики могут хранить в area_raw только первые 256 символов.
    if outage.announcement.source == "nesk":
        try:
            raw = json.loads(outage.announcement.raw_text)
            if isinstance(raw, list):
                matches = {row["location"] for row in raw if isinstance(row, dict)
                           and isinstance(row.get("location"), str) and row["location"][:256] == outage.area_raw}
                if len(matches) == 1:
                    return matches.pop()
        except (TypeError, ValueError):
            pass
    return outage.area_raw


def geocode_missing_outages(db: Session) -> None:
    now = datetime.now(timezone.utc)
    recent = now - timedelta(hours=OPEN_ENDED_HOURS)
    query = select(Outage).where(
        Outage.geocode_pending.is_(True),
        or_(Outage.geocode_checked_at.is_(None),
            Outage.geocode_checked_at <= now - timedelta(minutes=GEOCODE_RETRY_MIN)),
        or_(Outage.ends_at > now, Outage.ends_at.is_(None) & (Outage.starts_at > recent)),
    ).order_by(Outage.geocode_checked_at.asc().nulls_first(), Outage.starts_at, Outage.id).limit(BATCH_SIZE)
    geocoder = Geocoder()
    for outage in db.scalars(query).all():
        count = len(outage.map_points or [])
        geocoder.apply(db, outage, _retry_address(outage))
        if len(outage.map_points or []) > count:
            log.info("Найдены точки для отключения %s (%s): %s", outage.id, outage.utility, len(outage.map_points))
    db.commit()


async def background_loop() -> None:
    while True:
        try:
            async with pipeline_lock:
                result = await asyncio.to_thread(run_pipeline)
            log.info("Фоновый сбор: %s", result.model_dump())
        except Exception:
            log.exception("Фоновый сбор упал")
        await asyncio.sleep(COLLECT_INTERVAL_MIN * 60)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Сбор и разбор объявлений")
    parser.add_argument("command", nargs="?", choices=["collect", "process", "all"], default="all")
    parser.add_argument("--retry-errors", action="store_true")
    args = parser.parse_args()
    init_db()
    with SessionLocal() as session:
        if args.command in ("collect", "all"):
            print("Собрано новых объявлений:", collect(session))
        if args.command in ("process", "all"):
            print("Разобрано / ошибок:", process_pending(session, args.retry_errors, retry_transient=True))
