"""Источники объявлений и разбор их HTML."""
import logging
import re
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin

import httpx
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

MAX_LINKS = 5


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
    # сюжет «Плановые отключения света»
    Source("kaktus_electricity", "https://kaktus.media/?lable=40916", r"/doc/\d+_[^\"']*otkluch"),
    # TODO: водоканал, теплосеть, газ
]


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": "GdeSvetBot/0.1 (+https://github.com/nuzhee/GdeSvet)"},
        timeout=20,
        follow_redirects=True,
    )


def find_links(html: str, base_url: str, pattern: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    seen: dict[str, None] = {}
    for a in soup.find_all("a", href=True):
        url = urldefrag(urljoin(base_url, a["href"]))[0]
        if re.search(pattern, url):
            seen.setdefault(url)
    return list(seen)


def extract_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        tag.decompose()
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


def fetch_source(client: httpx.Client, source: Source, known_urls: set[str]) -> list[RawItem]:
    resp = client.get(source.list_url)
    resp.raise_for_status()
    items: list[RawItem] = []
    for url in find_links(resp.text, source.list_url, source.link_pattern)[:MAX_LINKS]:
        if url in known_urls:
            continue
        try:
            page = client.get(url)
            page.raise_for_status()
        except httpx.HTTPError as e:
            log.warning("Не удалось загрузить %s: %s", url, e)
            continue
        text = extract_text(page.text)
        if text:
            items.append(RawItem(source.key, url, text))
    return items
