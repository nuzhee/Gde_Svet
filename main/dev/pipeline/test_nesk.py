"""Проверки ежедневных и объединённых графиков НЭСК без сети."""
from unittest import TestCase

from pipeline.nesk import INDEX, parse_nesk_schedule, schedule_links


HEADER = """<tr><th>РЭС</th><th>Участок</th><th>С</th><th>До</th><th>Причина</th></tr>"""


def event(location: str, start: str = "09:00", end: str = "17:00") -> str:
    return f"<tr><td>РЭС</td><td>{location}</td><td>{start}</td><td>{end}</td><td>Ремонт</td></tr>"


def table(*rows: str) -> str:
    return "<table>" + HEADER + "".join(rows) + "</table>"


class NeskTest(TestCase):
    def test_combined_schedule(self):
        html = "<h2>График на 27-28.12.2026 г.</h2>" + table(
            '<tr><td colspan="5">на 27.12.26.</td></tr>',
            event("Улица 1"),
            '<tr><td colspan="5"><h3>на 28.12.26.</h3></td></tr>',
            HEADER,
            event("Улица 2", "10.30", "18:00"),
        )
        rows = parse_nesk_schedule(html)
        self.assertEqual([r["location"] for r in rows], ["Улица 1", "Улица 2"])
        self.assertEqual([r["starts_at"] for r in rows], [
            "2026-12-27T09:00:00+06:00", "2026-12-28T10:30:00+06:00",
        ])
        self.assertEqual([r["ends_at"] for r in rows], [
            "2026-12-27T17:00:00+06:00", "2026-12-28T18:00:00+06:00",
        ])

    def test_single_day_with_rowspans(self):
        html = "<h1>График 24.12.2026 г.</h1>" + table(
            '<tr><td rowspan="2">РЭС</td><td>Улица 1</td>'
            '<td rowspan="2">9:00</td><td rowspan="2">17:00</td><td>Ремонт</td></tr>',
            '<tr><td>Улица 2</td><td>Ремонт</td></tr>',
        )
        rows = parse_nesk_schedule(html)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row["district"], "РЭС")
            self.assertEqual(row["starts_at"], "2026-12-24T09:00:00+06:00")
            self.assertEqual(row["ends_at"], "2026-12-24T17:00:00+06:00")

    def test_separate_tables_with_dated_headings(self):
        html = ("<h1>График на 27-28.12.2026</h1><h2>27.12.26</h2>"
                + table(event("Улица 1")) + "<h2>28.12.26</h2>" + table(event("Улица 2")))
        rows = parse_nesk_schedule(html)
        self.assertEqual([r["starts_at"][:10] for r in rows], ["2026-12-27", "2026-12-28"])

    def test_date_header_before_columns_without_page_date(self):
        html = ('<h1>График работ</h1><table><tr><td colspan="5">На 27.12.2026 г.</td></tr>'
                + HEADER + event("Улица 1") + "</table>")
        self.assertEqual(parse_nesk_schedule(html)[0]["starts_at"], "2026-12-27T09:00:00+06:00")

    def test_ambiguous_range_is_not_assigned_to_wrong_day(self):
        for heading in ("27-28.12.2026", "27.12.2026 и 28.12.2026"):
            with self.subTest(heading=heading), self.assertRaisesRegex(ValueError, "Не определена дата"):
                parse_nesk_schedule(f"<h2>{heading}</h2>" + table(event("Улица 1")))

    def test_bad_event_does_not_return_partial_schedule(self):
        html = "<h2>27.12.2026</h2>" + table(event("Улица 1"), event("Улица 2", "неизвестно"))
        with self.assertRaisesRegex(ValueError, "Непонятное время"):
            parse_nesk_schedule(html)

    def test_combined_schedule_link(self):
        url = INDEX + "data-27-28122026-g/"
        html = f'<a href="{url}">График</a><a href="{url}#table">Повтор</a>'
        self.assertEqual(schedule_links(html), [url])
