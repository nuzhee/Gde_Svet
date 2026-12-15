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


class SchedulePage(HTMLParser):
    """Читает ссылки, заголовки и ячейки таблиц с сохранением их размеров."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.headings: list[str] = []
        self.tables = []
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
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th", "h1", "h2", "h3"):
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


def parse_nesk_schedule(html: str) -> list[dict]:
    page = SchedulePage()
    page.feed(html)
    date = re.search(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b", " ".join(page.headings))
    if not date:
        raise ValueError("В заголовке графика нет даты")
    day = datetime.strptime(date.group(), "%d.%m.%Y").replace(tzinfo=BISHKEK)
    events = []
    for table in page.tables:
        rows = expand_rows(table)
        if not any("участок" in row[1].lower() for row in rows[:3]):
            continue
        for district, location, start, end, reason in rows:
            if start.lower() in ("время", "с", "c") or not any((location, start, end, reason)):
                continue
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
