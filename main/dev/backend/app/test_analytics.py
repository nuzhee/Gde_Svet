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

    def add_notice(self, source, utility, start, end, *addresses):
        with Session(self.engine) as db:
            notice = Announcement(source=source, raw_text="Тест", text_hash=uuid4().hex, status="processed")
            notice.outages = [
                Outage(utility=utility, kind="planned", area_raw=address, starts_at=start, ends_at=end)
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
