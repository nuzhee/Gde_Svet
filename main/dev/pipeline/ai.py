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

SYSTEM_PROMPT = """Ты извлекаешь данные об отключениях коммунальных услуг в Бишкеке из объявлений.
Верни ТОЛЬКО JSON по схеме:
{"outages": [{"utility": "electricity|water|heating|gas", "kind": "planned|emergency",
"starts_at": "YYYY-MM-DDTHH:MM:SS+06:00 или YYYY-MM-DD", "ends_at": "... или null",
"reason": "коротко или null", "areas": ["микрорайон", ...]}]}
Правила:
1. electricity — свет; water — холодная/горячая вода; heating — отопление; gas — газ.
2. kind = emergency, если отключение аварийное, иначе planned.
3. Время местное (+06:00). Относительные даты и год определяй по дате публикации.
Дату публикации не подставляй вместо начала отключения. Не выдумывай часы.
Если указаны только дни, верни даты YYYY-MM-DD в обоих полях, конец диапазона включительно.
Если известны часы начала, верни время окончания с часами или ends_at = null, если часы окончания неизвестны.
Учитывай только Бишкек.
При переносе используй новую дату. Восстановление и отмена не создают отключений.
4. Каждой паре «дата + интервал времени» — отдельный элемент outages.
5. areas — только микрорайоны, жилмассивы, сёла. Улицы и номера домов НЕ возвращать.
6. Если название есть в списке известных микрорайонов — писать точно как в списке.
7. Если указаны только улицы, верни areas = []. Не угадывай район.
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
        resp = _request_model(payload)
        if resp.status_code == 503:
            sleep(2)
            resp = _request_model(payload)
        if resp.status_code == 503 and LLM_FALLBACK_MODEL and LLM_FALLBACK_MODEL != LLM_MODEL:
            log.warning("Модель %s недоступна. Разбор через %s", LLM_MODEL, LLM_FALLBACK_MODEL)
            resp = _request_model({**payload, "model": LLM_FALLBACK_MODEL})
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
