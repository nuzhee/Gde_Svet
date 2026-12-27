import json
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from pipeline import collector
from . import db as database, main
from .geocoder import Geocoder, _target_groups
from .models import Announcement, BotSubscription, Outage
from .schemas import NotificationAck


class GeocoderTest(TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        database.Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.db = Session(self.engine)
        self.addCleanup(self.db.close)
        self.now = datetime.now(timezone.utc)

    def add_outage(self, utility="electricity", address="отрезки ул. Абдумомунова, Фрунзе, бул. Эркиндик, Раззакова",
                   source="nesk", **kwargs):
        notice = Announcement(source=source, url="https://example.com", text_hash=f"{source}:{address}",
                              raw_text="Тест", status="processed")
        outage = Outage(utility=utility, kind="planned", area_raw=address[:256],
                        starts_at=self.now, ends_at=self.now + timedelta(days=1), **kwargs)
        notice.outages.append(outage)
        self.db.add(notice)
        self.db.commit()
        return outage

    def test_streets_and_implicit_prefixes(self):
        raw = "отрезки ул. Абдумомунова, Фрунзе, бул. Эркиндик, Раззакова"
        groups = _target_groups(raw, None)
        self.assertEqual([group[0].name for group in groups], [
            "улица Абдумомунова", "улица Фрунзе", "бул. Эркиндик", "улица Раззакова",
        ])
        groups = _target_groups("с. Байтик, улицы Колхозная, Школьная, пер. Таласский, сш №49", None)
        self.assertEqual(len(groups), 3)
        self.assertTrue(all(group[0].locality == "село Байтик" for group in groups))

    def test_house_and_boundaries(self):
        groups = _target_groups("ул. Севастопольская, ж/д № 20", None)
        self.assertEqual((groups[0][0].precision, groups[0][0].house), ("house", "20"))
        self.assertEqual(len(_target_groups("В границах улиц Фрунзе, ул. Раззакова", None)), 1)
        self.assertEqual([group[0].house for group in _target_groups("ул. Чуй, 12, 14", None)], ["12", "14"])

    def test_multiple_points_one_outage_api(self):
        outage = self.add_outage(area="Джал")
        coordinates = [(42.87, 74.61), (42.88, 74.62), (42.89, 74.63), (42.90, 74.64)]
        with patch.object(Geocoder, "_find", side_effect=coordinates):
            Geocoder().apply(self.db, outage)
        self.db.commit()
        self.db.refresh(outage)
        self.assertEqual(len(outage.map_points), 4)
        self.assertFalse(outage.geocode_pending)
        self.assertEqual((outage.lat, outage.lon), coordinates[0])
        self.assertEqual(len(main.to_out(outage, self.now).map_points), 4)
        self.assertEqual(len(self.db.scalars(select(Outage)).all()), 1)
        self.db.add(BotSubscription(chat_id=1, area="Джал"))
        self.db.commit()
        notifications = main.bot_pending(self.db)
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].outage.id, outage.id)
        main.bot_ack(NotificationAck(chat_id=1, outage_id=outage.id), self.db)
        self.assertEqual(main.bot_pending(self.db), [])

    def test_partial_retry_keeps_old_points(self):
        outage = self.add_outage(address="отрезки ул. Фрунзе, Раззакова")
        with patch.object(Geocoder, "_find", side_effect=[(42.87, 74.61), None]):
            Geocoder().apply(self.db, outage)
        self.assertTrue(outage.geocode_pending)
        self.assertEqual(len(outage.map_points), 1)
        with patch.object(Geocoder, "_find", side_effect=[None, (42.88, 74.62)]):
            Geocoder().apply(self.db, outage)
        self.assertFalse(outage.geocode_pending)
        self.assertEqual(len(outage.map_points), 2)
        self.assertEqual(outage.map_points[0]["lat"], 42.87)

    def test_retry_handles_all_utilities_and_keeps_ids(self):
        rows = [self.add_outage(utility=u, address=f"ул. Тест {i}", source=u)
                for i, u in enumerate(("electricity", "water", "gas", "heating"))]
        ids = [row.id for row in rows]
        recent = self.add_outage("water", "ул. Недавняя", "bishkek", geocode_checked_at=self.now)
        outdated = self.add_outage("gas", "ул. Старая", "gazprom")
        outdated.ends_at = self.now - timedelta(hours=1)
        self.db.commit()
        with patch.object(Geocoder, "_find", return_value=(42.88, 74.62)) as find:
            collector.geocode_missing_outages(self.db)
        self.assertEqual(find.call_count, 4)
        self.assertEqual([row.id for row in rows], ids)
        self.assertTrue(all(row.map_points and not row.geocode_pending for row in rows))
        self.assertIsNone(recent.lat)
        self.assertIsNone(outdated.lat)

    def test_retries_prioritize_unchecked_outages(self):
        old = self.add_outage("water", "ул. Старая", "bishkek", geocode_checked_at=self.now - timedelta(hours=1))
        new = self.add_outage("gas", "ул. Новая", "gazprom")
        with patch.object(collector, "BATCH_SIZE", 1), patch.object(Geocoder, "_find", return_value=None):
            collector.geocode_missing_outages(self.db)
            self.assertIsNotNone(new.geocode_checked_at)
            self.assertEqual(old.geocode_checked_at, (self.now - timedelta(hours=1)).replace(tzinfo=None))
            collector.geocode_missing_outages(self.db)
            self.assertGreater(old.geocode_checked_at, (self.now - timedelta(minutes=1)).replace(tzinfo=None))

    def test_retry_recovers_full_nesk_address(self):
        full = "отрезки ул. " + ", ".join(f"Улица {i}" for i in range(50))
        outage = self.add_outage(address=full)
        outage.announcement.raw_text = json.dumps([{"location": full}])
        self.assertEqual(collector._retry_address(outage), full)

    def test_existing_db_columns_added_without_deleting_rows(self):
        outage = self.add_outage()
        outage_id = outage.id
        self.db.close()
        with self.engine.begin() as conn:
            for column in ("map_points", "geocode_address", "geocode_pending", "geocode_checked_at"):
                conn.execute(text(f"ALTER TABLE outages DROP COLUMN {column}"))
        with patch.object(database, "engine", self.engine), patch.object(database, "SessionLocal", sessionmaker(self.engine)):
            database.init_db()
            database.init_db()  # повторный старт не должен ломать схему
        self.assertTrue({"map_points", "geocode_pending", "geocode_checked_at", "geocode_address"}
                        <= {column["name"] for column in inspect(self.engine).get_columns("outages")})
        restored = self.db.get(Outage, outage_id)
        self.assertEqual(restored.id, outage_id)
        self.assertTrue(restored.geocode_pending)
