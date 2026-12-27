"""Проверка координат объявлений через Яндекс Геокодер."""
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from pipeline.tls import https_context

from . import areas
from .config import YANDEX_GEOCODER_KEY
from .models import GeocodeCache, Outage
from .schemas import Precision

log = logging.getLogger(__name__)

YANDEX_URL = "https://geocode-maps.yandex.ru/1.x/"
CACHE_PREFIX = "yandex:aliases:"
WEST, SOUTH, EAST, NORTH = 74.35, 42.70, 74.85, 43.05
SEARCH_PARAMS = {
    "format": "json", "results": 1, "ll": "74.5900,42.8746", "spn": "0.6,0.6", "lang": "ru_RU",
}
STREET = re.compile(r"(?:^|\s)(?:ул(?:иц[аы]?)?|пр(?:оспект|-т)?|бул(?:ьвар)?|пер(?:еулок)?)(?:\.\s*|\s+|$)", re.I)
VILLAGE = re.compile(r"^с(?:ело)?(?:\.\s*|\s+)", re.I)
NEIGHBORHOOD = re.compile(r"^(?:ж/м|жилмассив|мкр\.?|микрорайон)\s+", re.I)
STREET_LIST = re.compile(r"^ул(?:ица|ицы)?(?:\.\s*|\s+)", re.I)
ZONE_PREFIX = re.compile(r"^в\s+границах(?:\s+улиц)?\b\s*:?\s*", re.I)
INTRO = re.compile(r"^отрезки\b\s*:?\s*", re.I)
HOUSE_TOKEN = r"\d+[а-яa-z]?(?:/\d+[а-яa-z]?)?"
HOUSE = re.compile(rf"(?:(?:(?:ж/д|ж\.\s*д\.?|д(?:ом)?\.?|жилой дом)\s*№?\s*|№\s*)?({HOUSE_TOKEN}))", re.I)
STREET_GROUP = re.compile(r"^(?:ул(?:иц[аы]?)?)(?:\.\s*|\s+)", re.I)
LIST_PREFIX = re.compile(r"\b(?:улицы|улиц)\b", re.I)
NOT_STREET = re.compile(r"^(?:сш|школа|детсад|детский сад|ТП|КТП|кв|дом|д|ж/д|ж\.д|с/т)(?:\s|\.|№|$)|^№", re.I)
PRECISION_RANK = {"area": 0, "street": 1, "house": 2}
AREA_TYPES = {"district", "locality"}
VILLAGE_ALIASES = {
    "аламедин": ("Бишкек", "Аламудун"),
    "беш кунгей": ("Чуйская область, Аламединский район", "Беш-Кюнгёй"),
    "кок жар": ("Бишкек", "Кок-Джар"),
}
STREET_ALIASES = {
    "кишиневской": "Кишинёвская",
    "п. лумумбы": "Патриса Лумумбы",
    "т. айтматова": "Торокула Айтматова",
}


@dataclass(frozen=True)
class Target:
    name: str
    precision: Precision
    locality: str = ""
    house: str = ""
    region: str = ""
    neighborhood: str = ""

    def query(self) -> str:
        village = self.name if self.precision == "area" else self.locality
        alias = VILLAGE_ALIASES.get(areas.normalize(village))
        if alias and (self.region or VILLAGE.match(village)):
            district, name = alias
            parts = (f"село {name}",) if self.precision == "area" else (f"село {name}", self.name, self.house)
            return ", ".join(part for part in ("Кыргызстан", district, *parts) if part)
        if self.precision != "area":
            name = _street_alias(self.name)
            parts = ("Кыргызстан", self.region, self.locality, self.neighborhood, name, self.house)
            return ", ".join(part for part in parts if part)
        return ", ".join(part for part in ("Кыргызстан", self.region, self.locality, self.name, self.house) if part)


def _place_key(name: str) -> str:
    name = areas.normalize(areas.find(name) or re.sub(r"^г\.\s*", "", name, flags=re.I))
    name = "бишкек" if name == "bishkek" else name
    alias = VILLAGE_ALIASES.get(name)
    return areas.normalize(alias[1]) if alias else name


def _street_alias(name: str) -> str:
    match = STREET.match(name)
    start = match.end() if match else 0
    return name[:start] + STREET_ALIASES.get(name[start:].casefold().replace("ё", "е"), name[start:])


def _street_key(name: str) -> str:
    return " ".join(re.findall(r"\w+", STREET.sub(" ", _street_alias(name).lower().replace("ё", "е"))))


def _targets(raw: str, area: str | None) -> list[Target]:
    """Принимаем явно названный дом, улицу или населённый пункт."""
    text, zone = ZONE_PREFIX.subn("", re.sub(r'[«»“”"]', "", raw.strip()))
    text, introductions = INTRO.subn("", text)
    text, _, detail = text.partition("(")
    text = text.strip()
    if zone:
        text = re.sub(r"\s+-\s+|[–—]", ",", text)
    elif introductions:
        text = re.split(r"\s+[-–—]\s+|[–—]", text, maxsplit=1)[0]
    parts = [part.strip() for part in re.split(r"[,;]", text) if part.strip()]
    villages = [VILLAGE.sub("", part) for part in parts if VILLAGE.match(part) and not STREET.search(part)]
    neighborhoods = [part for part in parts if NEIGHBORHOOD.match(part) and not STREET.search(part)]
    known = {match for part in parts if not HOUSE.fullmatch(part) and not STREET.search(part)
             and (match := areas.find(part))}
    village = villages[0] if len(villages) == 1 else ""
    locality = f"село {village}" if village else "Бишкек"
    region = "Чуйская область" if village else ""
    streets = [(idx, part) for idx, part in enumerate(parts) if STREET.search(part)]
    if (zone or introductions) and parts and not streets and not villages and not neighborhoods:
        streets = [(0, parts[0])]
    targets: list[Target] = []
    if zone:
        for _, street in streets:
            name = STREET_GROUP.sub("улица ", street).rstrip(".…")
            targets.append(Target(name, "street", locality, region=region))
    elif streets and not re.search(r"границ|пересеч|угол|перекр[её]ст", text, re.I):
        idx, street = streets[0]
        # Номер дома читаем только сразу после первой улицы.
        candidates = []
        for part in parts[idx + 1:]:
            match = HOUSE.fullmatch(part)
            if not match:
                break
            candidates.append(match.group(1))
        # Число в названии улицы («Жаштык 4») оставляем частью названия.
        # В нормализованном адресе номер дома следует после запятой или «д.».
        number = re.search(rf"\s+(?:д(?:ом)?\.?\s*|№\s*)({HOUSE_TOKEN})$", street, re.I)
        if number:
            street = street[:number.start()]
            candidates.insert(0, number[1])
        street = STREET_GROUP.sub("улица ", street).rstrip(".…")
        if len(streets) == 1 and len(candidates) == 1 and len(villages) <= 1 and not introductions:
            targets.append(Target(street, "house", locality, candidates[0], region))
        if street:
            targets.append(Target(street, "street", locality, region=region))
    if village:
        targets.append(Target(f"село {village}", "area", region=region))
    elif len(neighborhoods) == 1:
        prefix = "микрорайон" if neighborhoods[0].lower().startswith(("мкр", "микрорайон")) else "жилмассив"
        name = NEIGHBORHOOD.sub(f"{prefix} ", neighborhoods[0])
        targets.append(Target(name, "area", "Бишкек"))
        street_list, closing, _ = detail.partition(")")
        if closing and STREET_LIST.match(street_list.lstrip()):
            street_list = STREET_LIST.sub("", street_list.lstrip(), count=1)
            for part in re.split(r"[,;]", street_list):
                street = part.strip()
                if not street or HOUSE.fullmatch(street):
                    continue
                if re.match(r"(?:школа|детский сад|детсад)\b", street, re.I):
                    continue
                street = street if STREET.match(street) else f"улица {street}"
                targets.append(Target(street, "street", "Бишкек", neighborhood=name))
    elif area:
        targets.append(Target(area, "area"))
    elif len(known) == 1:
        targets.append(Target(next(iter(known)), "area"))
    elif len(parts) == 1 and not streets and not re.search(r"не указан|границ|пересеч|\bрайон\b", text, re.I):
        targets.append(Target(parts[0], "area"))
    return targets


def _target_groups(raw: str, area: str | None) -> list[list[Target]]:
    """Один список кандидатов на каждую явно названную улицу/адрес."""
    text = re.sub(r'[«»“”"]', "", raw.strip())
    # Границы зоны не означают отключение на каждой улице целиком.
    if ZONE_PREFIX.match(text):
        return [_targets(raw, area)]
    text, introduced = INTRO.subn("", text)
    text, _, detail = text.partition("(")
    if introduced:
        text = re.split(r"\s+[-–—]\s+|[–—]", text, maxsplit=1)[0]
    parts = [part.strip() for part in re.split(r"[,;]", text) if part.strip()]
    villages = [part for part in parts if VILLAGE.match(part) and not STREET.search(part)]
    neighborhoods = [part for part in parts if NEIGHBORHOOD.match(part) and not STREET.search(part)]
    if len(neighborhoods) == 1 and STREET_LIST.match(detail.lstrip()) and ")" in detail:
        detail = detail.partition(")")[0]
        parts.extend(part.strip() for part in re.split(r"[,;]", detail) if part.strip())
        introduced = 1
    if len(villages) > 1 or len(neighborhoods) > 1:
        return [_targets(raw, area)]
    explicit = [part for part in parts if STREET.match(part)]
    is_list = bool(introduced or LIST_PREFIX.search(text))
    if not is_list and len(explicit) < 2 and sum(bool(HOUSE.fullmatch(part)) for part in parts) < 2:
        return [_targets(raw, area)]
    locality = f"село {VILLAGE.sub('', villages[0])}" if villages else "Бишкек"
    region = "Чуйская область" if villages else ""
    neighborhood = neighborhoods[0] if neighborhoods else ""
    groups = []
    seen = set()
    in_list = bool(introduced)
    for index, part in enumerate(parts):
        if part in villages or part in neighborhoods or re.fullmatch(r"(?:г\.\s*)?Бишкек", part, re.I):
            continue
        if STREET.match(part):
            street = STREET_GROUP.sub("улица ", part).rstrip(".…")
            in_list = True
        elif (is_list and in_list and not HOUSE.fullmatch(part) and not NOT_STREET.match(part)
              and not re.fullmatch(r"\d+\s*[-–]\s*\d+", part)):
            # «отрезки ул. А, Б, В»: префикс улицы действует на весь список.
            if not re.search(r"\b(?:район|перекр[её]сток|границы|пересечение|участок)\b", part, re.I):
                street = f"улица {part}".rstrip(".…")
            else:
                continue
        else:
            continue
        street_target = Target(street, "street", locality, region=region, neighborhood=neighborhood)
        houses = []
        if not introduced:
            for following in parts[index + 1:]:
                match = HOUSE.fullmatch(following)
                if not match:
                    break
                houses.append(match.group(1))
        candidates = [[Target(street, "house", locality, house, region, neighborhood), street_target]
                      for house in houses] or [[street_target]]
        for group in candidates:
            key = group[0].query().casefold()
            if key not in seen:
                groups.append(group)
                seen.add(key)
    # Один явно названный адрес проходит прежнюю логику точности дома.
    if len(groups) < 2:
        return [_targets(raw, area)]
    return groups


def _matches(target: Target, metadata: dict) -> bool:
    kind = metadata["kind"]
    accepted = AREA_TYPES if target.precision == "area" else {target.precision}
    if kind not in accepted:
        return False
    address = metadata.get("Address") or {}
    if (address.get("country_code") or "KG").upper() != "KG":
        return False
    components = address.get("Components") or []
    name = next((part["name"] for part in reversed(components) if part["kind"] == kind), "")
    if target.precision == "area":
        return _place_key(name) == _place_key(target.name) != "бишкек"

    localities = {_place_key(part["name"]) for part in components if part["kind"] in AREA_TYPES}
    if _place_key(target.locality) not in localities:
        return False
    street = next((part["name"] for part in reversed(components) if part["kind"] == "street"), "")
    if _street_key(street) != _street_key(target.name):
        return False
    if target.precision == "house":
        return (
            metadata.get("precision") in {"exact", "number"}
            and name.casefold() == target.house.casefold()
        )
    return True


def _coordinates(data: dict, target: Target) -> tuple[float, float] | None:
    members = data["response"]["GeoObjectCollection"]["featureMember"]
    if not isinstance(members, list):
        raise ValueError("Некорректный список результатов Яндекса")
    if not members:
        return None
    result = members[0]["GeoObject"]
    metadata = result["metaDataProperty"]["GeocoderMetaData"]
    if not _matches(target, metadata):
        return None
    lon, lat = map(float, result["Point"]["pos"].split())
    return (lat, lon) if SOUTH <= lat <= NORTH and WEST <= lon <= EAST else None


class Geocoder:
    def __init__(self) -> None:
        self.retry_after = 0.0
        self.cache_prepared = False

    def _find(self, db: Session, target: Target) -> tuple[float, float] | None:
        if not YANDEX_GEOCODER_KEY:
            return None
        query = target.query()
        key = CACHE_PREFIX + json.dumps([target.precision, query.casefold()], ensure_ascii=False)
        now = datetime.now(timezone.utc)
        cached = db.get(GeocodeCache, key)
        if cached:
            checked = cached.updated_at
            if checked.tzinfo is None:
                checked = checked.replace(tzinfo=timezone.utc)
            ttl = timedelta(days=30) if cached.precision else timedelta(hours=12)
            if now - checked < ttl:
                return (cached.lat, cached.lon) if cached.lat is not None and cached.lon is not None else None
        if monotonic() < self.retry_after:
            return None

        try:
            params = urlencode({**SEARCH_PARAMS, "apikey": YANDEX_GEOCODER_KEY, "geocode": query})
            with urlopen(f"{YANDEX_URL}?{params}", context=https_context(), timeout=3.0) as response:
                point = _coordinates(json.load(response), target)
        except (OSError, AttributeError, KeyError, TypeError, ValueError) as error:
            # URL содержит ключ API, поэтому журналируем только код или класс ошибки.
            reason = f"HTTP {error.code}" if isinstance(error, HTTPError) else type(error).__name__
            log.warning("Яндекс Геокодер недоступен: %s", reason)
            self.retry_after = monotonic() + 60
            return None

        lat, lon = point if point else (None, None)
        values = {
            "lat": lat, "lon": lon, "precision": target.precision if point else None, "updated_at": now,
        }
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
        db.execute(insert(GeocodeCache).values(query=key, **values).on_conflict_do_update(
            index_elements=[GeocodeCache.query], set_=values, where=GeocodeCache.updated_at <= now,
        ))
        return point

    def apply(self, db: Session, outage: Outage, raw: str | None = None) -> None:
        if not self.cache_prepared:
            db.execute(delete(GeocodeCache).where(
                GeocodeCache.lat.is_(None),
                GeocodeCache.lon.is_(None),
                ~GeocodeCache.query.startswith(CACHE_PREFIX),
            ))
            self.cache_prepared = True
        address = raw or outage.geocode_address or outage.area_raw
        groups = [group for group in _target_groups(address, outage.area) if group]
        previous = {point.get("target"): point for point in (outage.map_points or [])}
        points = []
        pending = False
        for group in groups:
            key = group[0].query().casefold()
            best = previous.get(key)
            for target in group:
                point = self._find(db, target)
                if not point and target.precision == "area":
                    point = areas.VERIFIED_CENTERS.get(areas.find(target.name))
                if point:
                    if best is None or PRECISION_RANK[target.precision] >= PRECISION_RANK[best["precision"]]:
                        name = ", ".join(part for part in (target.name, target.house) if part)
                        best = {"target": key, "name": name, "lat": point[0], "lon": point[1],
                                "precision": target.precision}
                    break
            if best:
                points.append(best)
                if best["precision"] != group[0].precision:
                    pending = True
            else:
                pending = True
        if not points and len(groups) > 1:
            # Если неизвестны все перечисленные улицы, разрешён только явно названный район/село.
            for target in _targets(address, outage.area):
                if target.precision != "area":
                    continue
                point = self._find(db, target) or areas.VERIFIED_CENTERS.get(areas.find(target.name))
                if point:
                    points.append({"target": target.query().casefold(), "name": target.name,
                                   "lat": point[0], "lon": point[1], "precision": "area"})
                    break
        if points:
            # Сохраняем прежние поля API для старого фронтенда и бота.
            outage.map_points = points
            first = points[0]
            outage.lat, outage.lon, outage.precision = first["lat"], first["lon"], first["precision"]
        elif outage.map_points is None:
            outage.map_points = []
        # Не стираем ранее подтверждённые координаты из-за временного сбоя.
        outage.geocode_address = address
        outage.geocode_pending = pending or not groups
        outage.geocode_checked_at = datetime.now(timezone.utc)
