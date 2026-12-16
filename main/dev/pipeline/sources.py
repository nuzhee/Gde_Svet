"""Источники объявлений и разбор их HTML."""
import argparse
import json
import logging
import re
from dataclasses import asdict, dataclass
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from .tls import https_context
from .gazprom import render_page

log = logging.getLogger(__name__)

MAX_LINKS = 5
GENERIC_LINK_LABELS = {"", "подробнее", "читать далее", "читать полностью", "далее", "новость"}
NOTICE = re.compile(
    r"отключ|приостанов|не\s+буд[еу]т|прекращ|ограничени.{0,15}подач|перенос|ремонт"
    r"|без\s+(?:(?:горячей|холодной|питьевой)\s+)?(?:воды|отопления|тепла|газа)",
    re.I,
)
MUNICIPAL_UTILITY = re.compile(
    r"\bвод[аыуеой]\b|водоснабж|водопровод|отоплен|теплоснабж|теплоносител"
    r"|теплов\w+\s+энерги|подач\w*\s+тепла|без\s+тепла",
    re.I,
)


@dataclass
class Source:
    key: str
    list_url: str
    link_pattern: str


@dataclass
class RawItem:
    source: str
    url: str
    text: str


SOURCES: list[Source] = [
    Source("bishkek", "https://www.bishkek.gov.kg/ru/post", r"/ru/post/\d+/?$"),
    Source("gazprom", "https://www.gazprom.kg/consumers/news", r"/consumers/news/\d+/?$"),
    Source("gazprom", "https://www.gazprom.kg/consumers/work-schedule", r"/consumers/news/\d+/?$"),
]


def make_client() -> httpx.Client:
    return httpx.Client(
        verify=https_context(),
        headers={"User-Agent": "GdeSvetBot/0.1 (+https://github.com/nuzhee/GdeSvet)"},
        timeout=20,
        follow_redirects=True,
    )


def find_links(html: str, base_url: str, pattern: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    candidates: dict[str, bool | None] = {}
    base_host = (urlsplit(base_url).hostname or "").lower().removeprefix("www.")
    for a in soup.find_all("a", href=True):
        url = urldefrag(urljoin(base_url, a["href"]))[0]
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().removeprefix("www.")
        if parts.scheme not in {"http", "https"} or host != base_host:
            continue
        if not re.fullmatch(pattern, parts.path):
            continue
        # У карточки заголовок бывает в атрибутах ссылки или картинки.
        labels = [a.get_text(" ", strip=True), a.get("title", ""), a.get("aria-label", "")]
        labels.extend(img.get("alt", "") for img in a.find_all("img"))
        labels = [" ".join(label.split()) for label in labels]
        labels = [label for label in labels if label.strip(" .…").casefold() not in GENERIC_LINK_LABELS]
        url = f"https://{parts.netloc}{parts.path.rstrip('/')}"
        if any(NOTICE.search(label) for label in labels):
            candidates[url] = True
        elif labels and candidates.get(url) is None:
            candidates[url] = False
        else:
            candidates.setdefault(url, None)
    return [url for url, matches in candidates.items() if matches is not False]


def extract_article(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        tag.decompose()
    article = soup.find("article")
    if article:
        return article.get_text("\n", strip=True)
    # статья — родитель с наибольшим объёмом текста в <p>/<li>
    scores: dict[int, tuple[int, object]] = {}
    for el in soup.find_all(["p", "li"]):
        parent = el.find_parent(["article", "div", "section", "main"])
        if parent is None:
            continue
        total, _ = scores.get(id(parent), (0, parent))
        scores[id(parent)] = (total + len(el.get_text(strip=True)), parent)
    if not scores:
        return soup.get_text("\n", strip=True)
    best = max(scores.values(), key=lambda s: s[0])[1]
    return best.get_text("\n", strip=True)


def read_notice(html: str, source: Source, url: str) -> RawItem | None:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("h5") if source.key == "bishkek" else soup.find(["h1", "h2"])
    headline = title.get_text(" ", strip=True) if title else ""
    article = extract_article(soup)
    text = headline + "\n" + article
    if not NOTICE.search(text):
        return None
    if source.key == "bishkek":
        if not MUNICIPAL_UTILITY.search(text):
            return None
        published = re.search(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}", soup.get_text(" ", strip=True))
        if published:
            text = f"Опубликовано: {published.group()}\n{text}"
    elif not re.search(r"бишкек", text, re.I):
        return None
    return RawItem(source.key, url, text)


def fetch_source(client: httpx.Client, source: Source, known_urls: set[str]) -> list[RawItem]:
    items: list[RawItem] = []
    pages = [source.list_url]
    if source.key == "bishkek":
        pages.extend(f"{source.list_url}?page={number}" for number in range(2, 5))
    links = []
    for index_url in pages:
        found = []
        try:
            resp = client.get(index_url).raise_for_status()
        except httpx.HTTPError as error:
            log.warning("Не удалось получить %s: %s", index_url, error)
            if source.key != "gazprom":
                continue
        else:
            found = find_links(resp.text, str(resp.url), source.link_pattern)
        if source.key == "gazprom":
            try:
                rendered = find_links(render_page(index_url), index_url, source.link_pattern)
                found = rendered + found
            except (ImportError, ValueError) as error:
                log.warning("Не удалось открыть ленту Газпрома %s: %s", index_url, error)
        if not found:
            log.info("Нет подходящих ссылок на объявления в %s", index_url)
        links.extend(found)
    links = list(dict.fromkeys(links))
    known_count = sum(url in known_urls for url in links)
    filtered = failed = 0
    for url in links:
        if url in known_urls:
            continue
        try:
            notice = _load_notice(client, source, url)
        except (httpx.HTTPError, ImportError, ValueError) as error:
            failed += 1
            log.warning("Не удалось загрузить %s: %s", url, error)
            continue
        if notice is None:
            filtered += 1
            log.debug("Статья не прошла фильтр отключений: %s", url)
            continue
        items.append(notice)
        known_urls.add(url)
        if len(items) >= MAX_LINKS:
            break
    log.info(
        "Лента %s: ссылок %d, уже известных %d, принято %d, отсеяно %d, ошибок загрузки %d",
        source.list_url, len(links), known_count, len(items), filtered, failed,
    )
    return items


def _load_notice(client: httpx.Client, source: Source, url: str) -> RawItem | None:
    try:
        page = client.get(url).raise_for_status()
    except httpx.HTTPError as error:
        if source.key != "gazprom":
            raise
        log.warning("HTTP-загрузка %s не удалась, пробуем Chromium: %s", url, error)
        notice = None
    else:
        notice = read_notice(page.text, source, url)
    if notice is None and source.key == "gazprom":
        notice = read_notice(render_page(url, detail=True), source, url)
    return notice


def fetch_notice(client: httpx.Client, url: str) -> RawItem:
    parts = urlsplit(url)
    for source in SOURCES:
        expected_host = (urlsplit(source.list_url).hostname or "").lower().removeprefix("www.")
        actual_host = (parts.hostname or "").lower().removeprefix("www.")
        if parts.scheme != "https" or actual_host != expected_host:
            continue
        if re.fullmatch(source.link_pattern, parts.path):
            notice = _load_notice(client, source, url)
            if notice is None:
                raise ValueError("Объявление об отключении не найдено в HTML")
            return notice
    raise ValueError("Нужна ссылка на объявление мэрии Бишкека или Газпрома")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверка новостей без БД")
    parser.add_argument("--url", help="Проверить одну статью по ссылке")
    parser.add_argument("--parse", action="store_true", help="Разобрать текст через LLM")
    args = parser.parse_args()
    if args.parse:
        from .ai import AIError, parse_announcement
        from backend.app.config import LLM_API_KEY, LLM_MODEL

        if not (LLM_API_KEY and LLM_MODEL):
            parser.error("Заполните LLM_API_KEY и LLM_MODEL в backend/.env")

    with make_client() as client:
        if args.url:
            try:
                items = [fetch_notice(client, args.url)]
            except (httpx.HTTPError, ImportError, ValueError) as error:
                parser.exit(1, f"Ошибка загрузки статьи: {error}\n")
        else:
            seen_urls: set[str] = set()
            items = [item for source in SOURCES for item in fetch_source(client, source, seen_urls)]
    results = []
    for item in items:
        result = asdict(item)
        if args.parse:
            try:
                result.update(parse_announcement(item.text).model_dump(mode="json"))
            except AIError as error:
                result["error"] = str(error)
        results.append(result)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    if not results or any("error" in result for result in results):
        raise SystemExit(1)
