"""Вызов внешней OpenAI-совместимой LLM для разбора объявления."""
import json
import logging
import re
from datetime import datetime
from time import sleep

import httpx
from pydantic import ValidationError

from backend.app import areas
from backend.app.config import LLM_API_KEY, LLM_API_URL, LLM_FALLBACK_MODEL, LLM_MODEL, LLM_TIMEOUT_SEC, TZ

from .schemas import ParsedAnnouncement
from .tls import https_context

log = logging.getLogger(__name__)

MAX_TEXT_CHARS = 12_000
TRANSIENT_STATUSES = (408, 429, 500, 502, 503, 504)

SYSTEM_PROMPT = """Ты извлекаешь данные об отключениях коммунальных услуг в Бишкеке из объявлений.
Верни ТОЛЬКО JSON по схеме:
{"outages": [{"utility": "electricity|water|heating|gas", "kind": "planned|emergency",
"starts_at": "YYYY-MM-DDTHH:MM:SS+06:00 или YYYY-MM-DD", "ends_at": "... или null",
"reason": "коротко или null", "locations": [{"name": "адрес или название места", "area": "микрорайон, жилмассив, село или null"}]}]}
Правила:
1. electricity — свет; water — холодная/горячая вода; heating — отопление; gas — газ.
Если явно отключают и воду, и отопление, верни отдельное отключение для каждой услуги.
2. kind = emergency, если отключение аварийное, иначе planned.
3. Время местное (+06:00). Относительные даты и год определяй по дате публикации.
Дату публикации не подставляй вместо начала отключения. Не выдумывай часы.
Если указаны только дни, верни даты YYYY-MM-DD в обоих полях, конец диапазона включительно.
Если известны часы начала, верни время окончания с часами или ends_at = null, если часы окончания неизвестны.
Учитывай Бишкек и прилегающие населённые пункты, если они явно указаны.
При переносе используй новую дату. Восстановление и отмена не создают отключений.
4. Каждой паре «дата + интервал времени» — отдельный элемент outages.
5. locations — отдельный элемент для каждой явно затронутой локации. Формат name: «с. Орок, ул. Название, 12»
или «Бишкек, ул. Название, 12» для Бишкека. Для каждого явно перечисленного дома верни отдельный элемент
с тем же названием улицы. Диапазоны номеров не разворачивай. Сохраняй префиксы ул., проспект, село.
6. area — явно указанный микрорайон, жилмассив или село. Для известного места используй имя из списка.
Если указан только район или село, продублируй его в name. Не подставляй район по названию улицы.
7. Если улицы описывают границы зоны, сохрани их одним текстом в name, начиная с «В границах»,
и не перечисляй их как отдельные отключения. Если местоположение неизвестно, верни locations = [].
8. Нет отключений — {"outages": []}."""


class AIError(Exception):
    pass


def _post(payload: dict) -> httpx.Response:
    return httpx.post(
        f"{LLM_API_URL}/chat/completions",
        headers={"Authorization": f"Bearer {LLM_API_KEY}"},
        json=payload,
        verify=https_context(),
        timeout=LLM_TIMEOUT_SEC,
    )


def _request_model(payload: dict) -> httpx.Response:
    response = _post(payload)
    if response.status_code == 400:
        # Некоторые совместимые API не принимают response_format.
        compatible_payload = {**payload}
        compatible_payload.pop("response_format", None)
        response = _post(compatible_payload)
    return response


def _request_with_fallback(payload: dict) -> httpx.Response:
    fallback = LLM_FALLBACK_MODEL
    if not fallback or fallback == payload["model"]:
        response = _request_model(payload)
        if response.status_code == 503:
            sleep(2)
            return _request_model(payload)
        return response

    try:
        response = _request_model(payload)
        if response.status_code not in TRANSIENT_STATUSES and response.status_code != 404:
            return response
        cause = f"HTTP {response.status_code}"
    except httpx.TimeoutException:
        cause = "таймаут"
    log.warning("Модель %s недоступна (%s). Разбор через %s", payload["model"], cause, fallback)
    return _request_model({**payload, "model": fallback})


def parse_announcement(text: str, now: datetime | None = None) -> ParsedAnnouncement:
    if not LLM_API_KEY or not LLM_MODEL:
        raise AIError("Не заданы LLM_API_KEY или LLM_MODEL")
    now = now or datetime.now(TZ)
    user = (
        f"Сейчас: {now.astimezone(TZ):%Y-%m-%d %H:%M} (Бишкек, +06:00)\n"
        f"Известные микрорайоны: {', '.join(areas.names())}\n\n"
        f"Объявление:\n{text[:MAX_TEXT_CHARS]}"
    )
    payload = {
        "model": LLM_MODEL,
        "temperature": 0,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    try:
        resp = _request_with_fallback(payload)
        if resp.status_code != 200:
            raise AIError(f"LLM вернула статус {resp.status_code}: {resp.text[:200]}")
        content = resp.json()["choices"][0]["message"]["content"]
    except ImportError as e:
        raise AIError(f"Не удалось настроить HTTP-клиент LLM: {e}") from e
    except httpx.HTTPError as e:
        raise AIError(f"Ошибка сети при обращении к LLM: {e}") from e
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise AIError(f"Неожиданный ответ LLM: {e}") from e

    # модели иногда оборачивают JSON в ```json
    if not isinstance(content, str):
        raise AIError("LLM не вернула текст объявления")
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        raise AIError("В ответе LLM нет JSON")
    try:
        return ParsedAnnouncement.model_validate(json.loads(match.group(0)))
    except json.JSONDecodeError as e:
        raise AIError(f"LLM вернула некорректный JSON: {e}") from e
    except ValidationError as e:
        raise AIError(f"Ответ LLM не прошёл проверку: {e.errors()[0]['msg']}") from e
