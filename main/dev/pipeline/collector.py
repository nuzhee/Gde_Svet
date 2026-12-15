"""Pipeline: сбор объявлений -> LLM -> запись отключений в БД."""
import argparse
import asyncio
import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app import areas
from backend.app.config import COLLECT_INTERVAL_MIN, LLM_API_KEY, LLM_MODEL
from backend.app.db import SessionLocal, init_db
from backend.app.models import Announcement, Outage

from .ai import AIError, parse_announcement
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


def collect(db: Session) -> int:
    known = set(db.scalars(select(Announcement.url).where(Announcement.url.is_not(None))))
    added = 0
    with make_client() as client:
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
