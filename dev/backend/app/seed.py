"""Демо-данные без LLM: python -m app.seed."""
from datetime import datetime, timedelta

from app import areas
from app.collector import text_hash
from app.config import TZ
from app.db import SessionLocal, init_db
from app.models import Announcement, Outage

# (тип, вид, название как в объявлении, начало ч, конец ч или None, причина)
DEMO = [
    ("electricity", "planned", "8-й микрорайон", -1, 3, "Плановые работы на подстанции"),
    ("electricity", "emergency", "мкр. Джал", 0, 2, "Авария на кабельной линии"),
    ("water", "planned", "Тунгуч", -2, 4, "Замена задвижек"),
    ("water", "emergency", "Асанбай", -1, None, "Прорыв магистрального водопровода"),
    ("heating", "planned", "Восток-5", 2, 10, "Профилактика теплотрассы"),
    ("heating", "planned", "жилмассив Дордой", -3, 5, "Опрессовка сетей"),
    ("gas", "planned", "Кок-Жар", 1, 6, "Замена газового оборудования"),
    ("gas", "emergency", "Учкун", -1, 1, "Утечка на газопроводе"),
    ("electricity", "planned", "5 мкр", 24, 28, "Ремонт линий электропередачи"),
    ("water", "planned", "Улан", 26, 32, "Промывка водопроводных сетей"),
    ("electricity", "planned", "село Новопокровка", -1, 2, "Замена опор ЛЭП"),
]


def main() -> None:
    init_db()
    now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
    with SessionLocal() as db:
        # повторный запуск чистит старые демо-данные
        for old in db.query(Announcement).filter(Announcement.source == "demo"):
            db.delete(old)
        db.commit()
        for i, (utility, kind, name, start_h, end_h, reason) in enumerate(DEMO, 1):
            text = f"Демо-объявление №{i}: {utility}, {name}, {reason}"
            ann = Announcement(
                source="demo", url=None, raw_text=text, text_hash=text_hash(text), status="processed"
            )
            ann.outages.append(
                Outage(
                    utility=utility,
                    kind=kind,
                    area=areas.find(name),
                    area_raw=name,
                    starts_at=now + timedelta(hours=start_h),
                    ends_at=now + timedelta(hours=end_h) if end_h is not None else None,
                    reason=reason,
                )
            )
            db.add(ann)
        db.commit()
    print(f"Добавлено демо-отключений: {len(DEMO)}")


if __name__ == "__main__":
    main()
