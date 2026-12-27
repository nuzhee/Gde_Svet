"""Пересчёт карты для актуальных и предстоящих отключений."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, or_, select

from .config import OPEN_ENDED_HOURS, YANDEX_GEOCODER_KEY
from .db import SessionLocal, init_db
from .geocoder import Geocoder
from .main import status_of
from .models import GeocodeCache, Outage
from pipeline.collector import _retry_address


def regeocode(*, dry_run: bool = False) -> None:
    if not YANDEX_GEOCODER_KEY:
        raise SystemExit("Укажи YANDEX_GEOCODER_KEY в main/dev/backend/.env.")
    init_db()
    now = datetime.now(timezone.utc)
    recent = now - timedelta(hours=OPEN_ENDED_HOURS)
    geocoder = Geocoder()
    query = select(Outage).where(or_(
        Outage.ends_at > now,
        Outage.ends_at.is_(None) & (Outage.starts_at > recent),
    ))
    counts: Counter = Counter()
    unresolved = []
    with SessionLocal() as db:
        db.execute(delete(GeocodeCache).where(
            GeocodeCache.lat.is_(None),
            GeocodeCache.lon.is_(None),
            ~GeocodeCache.query.startswith("yandex:"),
        ))
        outages = db.scalars(query.order_by(Outage.starts_at, Outage.id)).all()
        for outage in outages:
            if status_of(outage, now) == "finished":
                continue
            if outage.geocode_pending or outage.geocode_checked_at is None:
                geocoder.apply(db, outage, _retry_address(outage))
            if outage.precision and outage.lat is not None and outage.lon is not None:
                counts[outage.precision] += 1
            else:
                unresolved.append((outage.id, outage.area_raw))
        if not dry_run:
            db.commit()
    print(f"Дома: {counts['house']}, улицы: {counts['street']}, районы/сёла: {counts['area']}, без точки: {len(unresolved)}")
    for outage_id, location in unresolved:
        print(f"  #{outage_id} {location}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Показать результат без записи координат")
    regeocode(dry_run=parser.parse_args().dry_run)
