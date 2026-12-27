"""Подключение к PostgreSQL: engine, сессия, Base."""
from collections.abc import Iterator

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from . import areas, models

    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        postgres = connection.dialect.name == "postgresql"
        existing = set() if postgres else {column["name"] for column in inspect(connection).get_columns("outages")}
        columns = {
            "date_only": "BOOLEAN NOT NULL DEFAULT FALSE",
            "lat": "DOUBLE PRECISION",
            "lon": "DOUBLE PRECISION",
            "precision": "VARCHAR(8)",
            "map_points": "JSON",
            "geocode_address": "TEXT",
            "geocode_pending": "BOOLEAN NOT NULL DEFAULT TRUE",
            "geocode_checked_at": "TIMESTAMP WITH TIME ZONE" if postgres else "DATETIME",
        }
        for name, definition in columns.items():
            if name not in existing:
                if_missing = "IF NOT EXISTS " if postgres else ""
                connection.execute(text(f"ALTER TABLE outages ADD COLUMN {if_missing}{name} {definition}"))

    # До разделения жилмассивов графики Ак-Орго сохранялись как Ак-Ордо.
    with SessionLocal.begin() as db:
        candidates = select(models.Outage).where(models.Outage.area == "Ак-Ордо")
        for outage in db.scalars(candidates):
            if areas.find_location(outage.area_raw) == "Ак-Орго":
                outage.area = "Ак-Орго"


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
