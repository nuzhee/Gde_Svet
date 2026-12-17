from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from . import main
from .db import Base
from .models import Announcement, Outage


class AnalyticsTest(TestCase):
    now = datetime(2026, 12, 17, 4, tzinfo=timezone.utc)

    def setUp(self):
        self.engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)

        def test_db():
            with Session(self.engine) as db:
                yield db

        main.app.dependency_overrides[main.get_db] = test_db
        self.addCleanup(main.app.dependency_overrides.pop, main.get_db)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        clock = self.enterContext(patch.object(main, "datetime", wraps=datetime))
        clock.now.side_effect = lambda tz: self.now.astimezone(tz)

    def add_notice(self, source, utility, start, end, *addresses, area=None, date_only=False):
        with Session(self.engine) as db:
            notice = Announcement(source=source, raw_text="Тест", text_hash=uuid4().hex, status="processed")
            notice.outages = [
                Outage(
                    utility=utility, kind="planned", area=area, area_raw=address,
                    starts_at=start, ends_at=end, date_only=date_only,
                )
                for address in addresses
            ]
            db.add(notice)
            db.commit()

    def test_history_statuses_and_covered_addresses(self):
        self.add_notice("gazprom", "gas", self.now - timedelta(hours=2), self.now + timedelta(hours=2), "Улица A", "Улица Б")
        self.add_notice("nesk", "electricity", self.now - timedelta(hours=4), self.now - timedelta(hours=3), "Улица A", "Улица Б")
        self.add_notice("bishkek", "water", self.now - timedelta(days=14), self.now - timedelta(days=13), "Улица A")
        self.add_notice("bishkek", "heating", self.now + timedelta(days=1), None, "Улица Б")
        self.add_notice("demo", "water", self.now - timedelta(hours=1), self.now + timedelta(hours=1), "Улица В")
        weekly = self.client.get("/api/analytics?days=7")
        self.assertEqual(weekly.status_code, 200)
        data = weekly.json()
        self.assertEqual((data["from_date"], data["to_date"]), ("2026-12-11", "2026-12-17"))
        self.assertEqual(data["resources"], {
            "electricity": {"total": 2, "active": 0, "planned": 0},
            "water": {"total": 0, "active": 0, "planned": 0},
            "heating": {"total": 0, "active": 0, "planned": 1},
            "gas": {"total": 1, "active": 1, "planned": 0},
        })
        monthly = self.client.get("/api/analytics?days=30").json()
        self.assertEqual(monthly["from_date"], "2026-11-18")
        self.assertEqual(monthly["resources"]["water"]["total"], 1)

    def test_bishkek_midnight_and_end_exclusion(self):
        start = datetime(2026, 12, 10, 18, tzinfo=timezone.utc)
        earlier = start - timedelta(hours=1)
        self.add_notice("nesk", "electricity", earlier, start, "Улица А")
        self.add_notice("nesk", "electricity", earlier, start + timedelta(seconds=1), "Улица Б")
        self.assertEqual(self.client.get("/api/analytics").json()["resources"]["electricity"]["total"], 1)

    def test_empty_and_invalid_period(self):
        response = self.client.get("/api/analytics")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(row == {"total": 0, "active": 0, "planned": 0} for row in response.json()["resources"].values()))
        self.assertEqual(self.client.get("/api/analytics?days=31").status_code, 422)

    def test_daily_counts_and_areas_for_multiday_notice(self):
        midnight = datetime(2026, 12, 16, 18, tzinfo=timezone.utc)
        self.add_notice(
            "gazprom", "gas", midnight - timedelta(hours=25), midnight,
            "Джал", "Жал", "Кок-Жар", "Улица А",
        )
        self.add_notice("nesk", "electricity", self.now, self.now + timedelta(hours=2), "Улица Б", area="Джал")
        data = self.client.get("/api/analytics").json()

        self.assertEqual(len(data["daily"]), 7)
        self.assertEqual(data["daily"][:4], [
            {"date": f"2026-12-{day}", "resources": {}} for day in range(11, 15)
        ])
        self.assertEqual(data["daily"][-3:], [
            {"date": "2026-12-15", "resources": {"gas": 1}},
            {"date": "2026-12-16", "resources": {"gas": 1}},
            {"date": "2026-12-17", "resources": {"electricity": 1}},
        ])
        self.assertEqual(data["areas"], {"Джал": {"gas": 1, "electricity": 1}, "Кок-Жар": {"gas": 1}})
        self.assertEqual(data["durations"]["gas"], {"count": 1, "total_seconds": 25 * 3600})

    def test_duration_uses_only_positive_intervals_with_published_times(self):
        start = self.now - timedelta(hours=4)
        self.add_notice("nesk", "electricity", start, self.now, "Адрес А", "Адрес Б")
        self.add_notice("bishkek", "water", start, None, "Адрес А")
        self.add_notice("gazprom", "gas", start, self.now, "Адрес А", date_only=True)
        self.add_notice("nesk", "electricity", start, start, "Адрес А")
        self.add_notice("nesk", "electricity", start, start - timedelta(hours=1), "Адрес А")
        self.add_notice("nesk", "electricity", start - timedelta(days=8), self.now - timedelta(days=8), "Адрес А")

        weekly = self.client.get("/api/analytics").json()
        self.assertEqual(weekly["durations"]["electricity"], {"count": 2, "total_seconds": 8 * 3600})
        self.assertEqual(weekly["durations"]["water"], {"count": 0, "total_seconds": 0})
        self.assertEqual(weekly["durations"]["gas"], {"count": 0, "total_seconds": 0})
        monthly = self.client.get("/api/analytics?days=30").json()
        self.assertEqual(monthly["durations"]["electricity"], {"count": 3, "total_seconds": 12 * 3600})
