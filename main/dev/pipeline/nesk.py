"""Дневные графики Бишкек ПЭС. Запуск из main/dev: python -m pipeline.nesk."""
import json
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen

from .tls import https_context

INDEX = "https://bipes.nesk.kg/ru/abonentam/perechen-uchastkov-rabot/"
BISHKEK = timezone(timedelta(hours=6))
DATE_PATTERN = r"\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2})"
DATE_LABEL = re.compile(rf"(?:на\s+)?({DATE_PATTERN})\s*\.?\s*(?:г\.?)?", re.I)


class SchedulePage(HTMLParser):
    """Читает ссылки, заголовки и ячейки таблиц с сохранением их размеров."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.headings: list[str] = []
        self.tables = []
        self.table_headings: list[list[str]] = []
        self.field = ""
        self.parts = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        attributes = dict(attrs)
        if tag == "a":
            link = urljoin(INDEX, attributes.get("href") or "")
            path = urlsplit(link).path
            if link.startswith(INDEX) and re.search(r"/data-[^/]+/?$", path):
                self.links.append(link.split("#")[0])
        elif tag == "table":
            self.tables.append([])
            self.table_headings.append(self.headings.copy())
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th", "h1", "h2", "h3") and not self.field:
            self.field = tag
            self.parts = []
            self.height = int(attributes.get("rowspan") or 1)
            self.width = int(attributes.get("colspan") or 1)
        elif tag in ("br", "p"):
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self.field:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != self.field:
            return
        text = " ".join("".join(self.parts).split())
        if tag in ("td", "th"):
            if self.tables and self.tables[-1]:
                self.tables[-1][-1].append((text, self.height, self.width))
        else:
            self.headings.append(text)
        self.field = ""


def schedule_links(html: str) -> list[str]:
    page = SchedulePage()
    page.feed(html)
    return list(dict.fromkeys(page.links))


def expand_rows(rows: list) -> list[list[str]]:
    # В соседних строках общие часы и название РЭС могут отсутствовать.
    grid = [{} for _ in rows]
    for index, row in enumerate(rows):
        column = 0
        for value, height, width in row:
            while column in grid[index]:
                column += 1
            for line in range(index, min(index + height, len(rows))):
                for position in range(column, min(column + width, 5)):
                    grid[line][position] = value
            column += width
    return [[row.get(i, "") for i in range(5)] for row in grid]


def _parse_day(value: str) -> datetime:
    fmt = "%d.%m.%Y" if len(value.rsplit(".", 1)[1]) == 4 else "%d.%m.%y"
    return datetime.strptime(value, fmt).replace(tzinfo=BISHKEK)


def _heading_day(headings: list[str]) -> datetime | None:
    for heading in reversed(headings):
        dates = re.findall(rf"(?<!\d){DATE_PATTERN}(?!\d)", heading)
        if not dates:
            continue
        # A range such as 27-28.12.2026 is not a date for every row.
        if len(set(dates)) > 1 or re.search(rf"\b\d{{1,2}}\s*(?:[-–—,]|и)\s*{DATE_PATTERN}", heading, re.I):
            return None
        return _parse_day(dates[0])
    return None


def _section_day(row: list) -> datetime | None:
    # Read the original cells before colspan/rowspan repeats the date as a time.
    labels = [value for value, _, _ in row if value]
    if not labels:
        return None
    matches = [DATE_LABEL.fullmatch(label) for label in labels]
    if not all(matches):
        return None
    days = {_parse_day(match[1]) for match in matches if match}
    if len(days) == 1:
        return days.pop()
    raise ValueError("В строке графика указаны разные даты")


def parse_nesk_schedule(html: str) -> list[dict]:
    page = SchedulePage()
    page.feed(html)
    events = []
    for table, headings in zip(page.tables, page.table_headings):
        rows = expand_rows(table)
        if not any("участок" in row[1].lower() for row in rows[:3]):
            continue
        day = _heading_day(headings)
        for raw_row, (district, location, start, end, reason) in zip(table, rows):
            section_day = _section_day(raw_row)
            if section_day is not None:
                day = section_day
                continue
            if start.lower() in ("время", "с", "c") or not any((location, start, end, reason)):
                continue
            if day is None:
                raise ValueError(f"Не определена дата для участка {location}")
            clocks = []
            for value in (start, end):
                match = re.fullmatch(r"(\d{1,2})\s*[:.]\s*(\d{2})", value)
                if not match:
                    raise ValueError(f"Непонятное время {value!r} для участка {location}")
                clocks.append(day.replace(hour=int(match[1]), minute=int(match[2])))
            if not location or clocks[1] <= clocks[0]:
                raise ValueError(f"Проверьте строку графика: {location} {start}–{end}")
            events.append({
                "utility": "electricity",
                "kind": "planned",
                "district": district,
                "location": location,
                "starts_at": clocks[0].isoformat(),
                "ends_at": clocks[1].isoformat(),
                "reason": reason,
            })
    if not events:
        raise ValueError("В графике НЭСК нет распознанных участков")
    return events


def download(url: str) -> str:
    with urlopen(url, timeout=20, context=https_context()) as response:
        return response.read().decode("utf-8-sig")


if __name__ == "__main__":
    try:
        links = schedule_links(download(INDEX))
    except (OSError, ValueError) as error:
        raise SystemExit(f"Не удалось получить список НЭСК: {error}") from error
    if not links:
        raise SystemExit("Ссылки на графики НЭСК не найдены")
    for url in links:
        print(url)
        try:
            print(json.dumps(parse_nesk_schedule(download(url)), ensure_ascii=False, indent=2))
        except (OSError, ValueError) as error:
            print(f"Ошибка загрузки графика: {error}")
