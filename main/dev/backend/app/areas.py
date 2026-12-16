"""Справочник микрорайонов: поиск канонического имени по названию из текста."""
import json
import re
from pathlib import Path

from .schemas import AreaOut

_STOP_PREFIXES = ("микрорайон", "жилмассив")
_STOP_WORDS = {"мкр", "мкрн", "массив", "жилой", "село", "с"}


def normalize(name: str) -> str:
    s = name.lower().replace("ё", "е").replace("ж/м", " ")
    s = re.sub(r"[\"'`«»“”„().,]", " ", s)
    # «8-й» -> «8», пока дефис не заменён пробелом
    s = re.sub(r"(\d+)\s*-\s*(?:й|я|е|ый|ой|ая|го)\b", r"\1", s)
    s = s.replace("-", " ")
    words = [w for w in s.split() if w not in _STOP_WORDS and not w.startswith(_STOP_PREFIXES)]
    return " ".join(words)


_raw = json.loads((Path(__file__).parent / "areas.json").read_text(encoding="utf-8"))
AREAS: list[AreaOut] = [AreaOut(name=a["name"], lat=a["lat"], lon=a["lon"]) for a in _raw]
VERIFIED_CENTERS = {a["name"]: (a["lat"], a["lon"]) for a in _raw if a.get("verified")}
_INDEX: dict[str, str] = {}
for _a in _raw:
    for _n in [_a["name"], *_a.get("aliases", [])]:
        _INDEX.setdefault(normalize(_n), _a["name"])


def find(name: str) -> str | None:
    return _INDEX.get(normalize(name))


def find_location(location: str) -> str | None:
    return find(re.split(r"[(,;]", location, maxsplit=1)[0])


def names() -> list[str]:
    return [a.name for a in AREAS]
