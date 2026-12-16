"""Pipeline: сбор объявлений -> LLM -> запись отключений в БД."""
import argparse
import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime

import httpx

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app import areas
from backend.app.config import COLLECT_INTERVAL_MIN, LLM_API_KEY, LLM_MODEL
from backend.app.db import SessionLocal, init_db
from backend.app.models import Announcement, Outage

from .ai import AIError, parse_announcement
from .nesk import INDEX, parse_nesk_schedule, schedule_links
from .schemas import CollectResult, ParsedAnnouncement
from .sources import SOURCES, fetch_source, make_client

log = logging.getLogger(__name__)

BATCH_SIZE = 20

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


def save_schedule(db: Session, url: str, events: list[dict]) -> bool:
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
    ann.outages = [
        Outage(
            utility="electricity",
            kind="planned",
            area=areas.find(re.split(r"[(,;]", row["location"], maxsplit=1)[0]),
            area_raw=row["location"][:256],
            starts_at=datetime.fromisoformat(row["starts_at"]),
            ends_at=datetime.fromisoformat(row["ends_at"]),
            reason=row["reason"][:512],
        )
        for row in events
    ]
    db.commit()
    return True


def collect_nesk(db: Session, client: httpx.Client) -> int:
    links = schedule_links(client.get(INDEX).raise_for_status().text)
    if not links:
        log.warning("НЭСК: не найдены ссылки на графики")
    count = 0
    for url in links:
        try:
            html = client.get(url).raise_for_status().text
            if save_schedule(db, url, parse_nesk_schedule(html)):
                count += 1
        except (ValueError, httpx.HTTPError, IntegrityError) as error:
            db.rollback()
            log.warning("НЭСК: пропущен график %s: %s", url, error)
    return count


def collect(db: Session) -> int:
    known = set(db.scalars(select(Announcement.url).where(Announcement.url.is_not(None))))
    added = 0
    with make_client() as client:
        try:
            added += collect_nesk(db, client)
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


def save_outages(db: Session, ann: Announcement, parsed: ParsedAnnouncement) -> int:
    ann.outages.clear()
    count = 0
    for o in parsed.outages:
        for name in o.areas or ["не указан"]:
            ann.outages.append(
                Outage(
                    utility=o.utility,
                    kind=o.kind,
                    area=areas.find(name),
                    area_raw=name[:256],
                    starts_at=o.starts_at,
                    ends_at=o.ends_at,
                    date_only=o.date_only,
                    reason=o.reason[:512] if o.reason else None,
                )
            )
            count += 1
    return count


def process_one(db: Session, ann: Announcement) -> bool:
    try:
        parsed = parse_announcement(ann.raw_text)
    except AIError as e:
        log.warning("Объявление %s не разобрано: %s", ann.id, e)
        ann.status = "error"
        ann.error = str(e)
        db.commit()
        return False
    save_outages(db, ann, parsed)
    ann.status = "processed"
    ann.error = None
    db.commit()
    return True


def process_pending(db: Session, retry_errors: bool = False) -> tuple[int, int]:
    if not (LLM_API_KEY and LLM_MODEL):
        # без ключа не помечаем объявления ошибочными — разберём, когда ключ появится
        log.warning("Не заданы LLM_API_KEY или LLM_MODEL — разбор пропущен")
        return 0, 0
    statuses = ["new", "error"] if retry_errors else ["new"]
    batch = db.scalars(
        select(Announcement).where(Announcement.status.in_(statuses)).order_by(Announcement.id).limit(BATCH_SIZE)
    ).all()
    ok = errors = 0
    for ann in batch:
        if process_one(db, ann):
            ok += 1
        else:
            errors += 1
    return ok, errors


def run_pipeline(retry_errors: bool = False) -> CollectResult:
    with SessionLocal() as db:
        try:
            collected = collect(db)
        except Exception:
            log.exception("Сбор объявлений завершился ошибкой")
            db.rollback()
            collected = 0
        ok, errors = process_pending(db, retry_errors)
    return CollectResult(collected=collected, processed=ok, errors=errors)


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
            print("Разобрано / ошибок:", process_pending(session, args.retry_errors))
