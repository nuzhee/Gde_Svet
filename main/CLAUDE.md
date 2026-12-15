# CLAUDE.md — GdeSvet

## О проекте

GdeSvet — веб-платформа мониторинга коммунальных отключений в Бишкеке (Hack Bishkek 2026).
Система собирает объявления коммунальных служб, разбирает их внешней LLM и показывает отключения
света, воды, отопления и газа на карте **с точностью до микрорайона** (точные адреса не нужны).

## Стек (только это, ничего не добавлять без запроса)

- Python 3.11+, FastAPI, Uvicorn
- PostgreSQL 16, SQLAlchemy 2.0 (синхронный, `Mapped`/`mapped_column`), драйвер `psycopg[binary]`
- Pydantic v2 (идёт с FastAPI)
- `httpx` — запросы к источникам и к LLM API
- `beautifulsoup4` — разбор HTML источников
- Frontend: HTML + CSS + Vanilla JS, Leaflet 1.9 с CDN, тайлы OpenStreetMap

## Главные правила

1. **Простая архитектура.** Один файл — одна задача. Никаких слоёв `services/`, `repositories/`, `interfaces/`, DI-контейнеров, базовых абстрактных классов.
2. **Минимум зависимостей.** Не добавлять пакеты сверх списка выше. Запрещены: Celery, Redis, Alembic, PostGIS, python-dotenv, SDK провайдеров LLM, любые npm-пакеты и сборщики.
3. **Без избыточных абстракций.** Функция лучше класса. Абстракция — только при втором реальном использовании.
4. **Короткие комментарии**: одна строка, по-русски, объясняют «зачем», а не «что». В начале каждого модуля — однострочный docstring.
5. Аннотации типов во всех функциях. Имена в коде — английские, тексты для пользователя — русские.
6. Ошибки внешних сервисов (источник, LLM) логируются и **не роняют** pipeline.
7. Не коммитить `.env`. Не хардкодить ключи.

## Структура репозитория

Репозиторий `GdeSvet`, ветка `main`. Весь код — в папке `dev/`:

```
GdeSvet/
├── CLAUDE.md
├── README.md
└── dev/
    ├── docker-compose.yml       # только PostgreSQL
    ├── backend/
    │   ├── __init__.py
    │   ├── requirements.txt
    │   ├── .env.example
    │   └── app/
    │       ├── __init__.py
    │       ├── main.py          # API, раздача фронтенда и запуск фонового сбора
    │       ├── config.py        # настройки из .env
    │       ├── db.py            # engine, сессия, Base, init_db, get_db
    │       ├── models.py        # таблицы SQLAlchemy
    │       ├── schemas.py       # Pydantic-схемы API
    │       ├── areas.py         # поиск микрорайона по названию
    │       ├── areas.json       # справочник микрорайонов
    │       └── seed.py          # демо-данные без LLM
    ├── pipeline/
    │   ├── __init__.py
    │   ├── sources.py           # источники и разбор HTML
    │   ├── ai.py                # промпт и вызов внешней LLM
    │   ├── schemas.py           # схемы ответа LLM и результата сбора
    │   └── collector.py         # фоновый сбор, запись в БД и CLI
    └── frontend/
        ├── index.html
        ├── style.css
        └── app.js
```

## Поток данных

```
источники -> pipeline/sources.py -> announcements (status=new)
          -> pipeline/ai.py (LLM) -> проверка Pydantic -> areas.find() -> outages
          -> /api/outages -> frontend (Leaflet)
```

Один процесс FastAPI: API + статика фронтенда + фоновая `asyncio`-задача сбора в `lifespan`.
Синхронный код pipeline вызывать через `asyncio.to_thread`. Ручной и фоновый запуск pipeline
не должны идти одновременно — общий `asyncio.Lock`.

---

## Backend — подробная спецификация

### `requirements.txt`

```
fastapi>=0.115
uvicorn>=0.30
sqlalchemy>=2.0
psycopg[binary]>=3.2
httpx>=0.27
beautifulsoup4>=4.12
tzdata; sys_platform == "win32"
```

### `config.py`

- Свой загрузчик `.env` (~10 строк) из `dev/backend/.env`; уже заданные переменные окружения имеют приоритет (`os.environ.setdefault`).
- Константы: `DATABASE_URL`, `LLM_API_URL` (без завершающего `/`), `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT_SEC=60`, `COLLECT_INTERVAL_MIN=30` (0 — выключено), `ADMIN_TOKEN`, `OPEN_ENDED_HOURS=12`, `TZ = ZoneInfo("Asia/Bishkek")`, `BACKEND_DIR`, `FRONTEND_DIR` (`dev/frontend`).
- Больше нигде `os.getenv` не вызывать.

### `.env.example`

```env
DATABASE_URL=postgresql+psycopg://gdesvet:gdesvet@localhost:5432/gdesvet
# Любой OpenAI-совместимый API: OpenAI, OpenRouter, DeepSeek и т.д.
LLM_API_URL=https://api.openai.com/v1
LLM_API_KEY=
LLM_MODEL=
LLM_TIMEOUT_SEC=60
COLLECT_INTERVAL_MIN=30
ADMIN_TOKEN=change-me
OPEN_ENDED_HOURS=12
```

### `db.py`

`engine = create_engine(DATABASE_URL, pool_pre_ping=True)`, `SessionLocal` (`expire_on_commit=False`),
`class Base(DeclarativeBase)`, `init_db()` — `Base.metadata.create_all()` (миграций нет),
`get_db()` — генератор сессии для `Depends`.

### `models.py`

**`Announcement`** (`announcements`) — сырое объявление:

| Поле | Тип | Примечание |
|---|---|---|
| id | int PK | |
| source | String(64) | `kaktus_electricity`, `telegram`, `manual`, `demo` |
| url | String(1024) NULL | |
| raw_text | Text | |
| text_hash | String(64) UNIQUE | sha256 от `" ".join(text.lower().split())` |
| status | String(16), index | `new` / `processed` / `error` |
| error | Text NULL | |
| fetched_at | timestamptz | default now (UTC) |

Связь `outages` с `cascade="all, delete-orphan"`.

**`Outage`** (`outages`) — одна запись = одно отключение в одном микрорайоне:

| Поле | Тип | Примечание |
|---|---|---|
| id | int PK | |
| announcement_id | FK `announcements.id`, ON DELETE CASCADE | |
| utility | String(16), index | `electricity` / `water` / `heating` / `gas` |
| kind | String(16) | `planned` / `emergency` |
| area | String(128) NULL, index | каноническое имя из справочника; NULL — не найден |
| area_raw | String(256) | как в объявлении; `"не указан"`, если LLM не назвала |
| starts_at | timestamptz, index | |
| ends_at | timestamptz NULL | |
| reason | String(512) NULL | |

Координат в БД нет — они в справочнике. Статус в БД **не хранится**.

### `backend/app/schemas.py` и `pipeline/schemas.py`

Типы: `Utility = Literal["electricity","water","heating","gas"]`, `Kind = Literal["planned","emergency"]`, `Status = Literal["planned","active","finished"]`.

Ответ LLM описан в `pipeline/schemas.py`.

- `ParsedOutage`: `utility`, `kind="planned"`, `starts_at: datetime`, `ends_at: datetime | None`, `reason: str | None`, `areas: list[str] = []`.
  - Валидатор: время без зоны → добавить `TZ`.
  - Валидатор: убрать пустые строки из `areas`, `strip()`.
  - Если `ends_at <= starts_at` → `ends_at = None`.
- `ParsedAnnouncement`: `outages: list[ParsedOutage] = []`.

Схемы API в `backend/app/schemas.py` включают `OutageOut` (id, utility, kind, status, area, area_raw, starts_at, ends_at, reason, source_url), `OutageDetail(OutageOut)` с полем `raw_text`, `AreaOut` (name, lat, lon), `StatsOut` (active: dict[str,int], planned: dict[str,int], announcements: dict[str,int]) и `AnnouncementIn` (text min 20 символов, url опционально, source="manual"). Результат сбора `CollectResult` (collected, processed, errors) определён в `pipeline/schemas.py`.

### `areas.json` и `areas.py`

Формат справочника:

```json
[{"name": "Тунгуч", "aliases": ["мкр Тунгуч"], "lat": 42.845, "lon": 74.650}]
```

Заполнить ~40 микрорайонов и жилмассивов Бишкека: 1–12 мкр (имена вида `"8 мкр"`), Джал, Верхний Джал,
Асанбай, Восток-5, Тунгуч, Улан, Аламедин-1, Кок-Жар, Учкун, Юг-2, Магистраль, Городок строителей,
Пишпек, Кара-Жыгач (алиас «Карагачевая роща»), Каинды, Чалбай, Нижний Орок, Ак-Босого, Дордой,
Калыс-Ордо, Мурас-Ордо, Ак-Ордо, Арча-Бешик, Тендик, Красный Строитель, Кызыл-Аскер, Рабочий городок,
Орто-Сай, Келечек, Маевка. Координаты центра — приблизительные, команда сверит вручную; отметить это в README.

`areas.py`:
- `normalize(name)`: lower, `ё→е`, убрать кавычки/точки/скобки, `-` → пробел, `"8-й"` → `"8"`, выкинуть слова `микрорайон*`, `мкр`, `мкрн`, `жилмассив*`, `жилой массив`, `ж/м`, `массив`, `с.`/`село`, схлопнуть пробелы.
  Итог: «8-й микрорайон», «мкр 8», «8 мкр» → `"8"`; «жилмассив "Ак-Ордо"» → `"ак ордо"`.
- Справочник грузится один раз при импорте: список `AREAS: list[AreaOut]` и индекс `normalize(name|alias) → name`.
- `find(name) -> str | None`, `names() -> list[str]`.

### `pipeline/ai.py` — внешняя LLM

- Один `httpx.post(f"{LLM_API_URL}/chat/completions", ...)` с `Authorization: Bearer {LLM_API_KEY}`, `temperature=0`, `response_format={"type": "json_object"}`. **Без SDK.**
- Если ответ 400 и был `response_format` → повторить без него (не все провайдеры поддерживают).
- Из ответа вырезать JSON регуляркой `\{.*\}` (DOTALL) — модели иногда оборачивают в ```` ```json ````.
- Текст объявления обрезать до 12 000 символов.
- Все ошибки (сеть, статус != 200, JSON, валидация) → `AIError` с понятным текстом. Если нет ключа или модели — `AIError("Не заданы LLM_API_KEY или LLM_MODEL")`.
- `parse_announcement(text, now=None) -> ParsedAnnouncement`.

Системный промпт (константа `SYSTEM_PROMPT`), смысл:

```
Ты извлекаешь данные об отключениях коммунальных услуг в Бишкеке из объявлений.
Верни ТОЛЬКО JSON по схеме:
{"outages": [{"utility": "electricity|water|heating|gas", "kind": "planned|emergency",
"starts_at": "YYYY-MM-DDTHH:MM:SS+06:00", "ends_at": "... или null",
"reason": "коротко или null", "areas": ["микрорайон", ...]}]}
Правила:
1. electricity — свет; water — холодная/горячая вода; heating — отопление; gas — газ.
2. kind = emergency, если отключение аварийное, иначе planned.
3. Время местное (+06:00). Если год не указан — ближайшая подходящая дата относительно текущей.
4. Каждой паре «дата + интервал времени» — отдельный элемент outages.
5. areas — только микрорайоны, жилмассивы, сёла. Улицы и номера домов НЕ возвращать.
6. Если название есть в списке известных микрорайонов — писать точно как в списке.
7. Если указаны только улицы — назвать микрорайон, только если уверен; иначе areas = [].
8. Нет отключений — {"outages": []}.
```

Пользовательское сообщение: текущая дата/время по Бишкеку, список `areas.names()` через запятую, текст объявления.

### `pipeline/sources.py`

- `@dataclass Source(key, list_url, link_pattern)` — страница-список и регулярка для ссылок на объявления.
- `@dataclass RawItem(source, url, text)`.
- `SOURCES`: пока один источник — `Source("kaktus_electricity", "https://kaktus.media/?lable=40916", r"/doc/\d+_[^\"']*otkluch")` (сюжет «Плановые отключения света»). Остальные (водоканал, теплосеть, газ) — `# TODO`.
- `make_client()`: `httpx.Client` с `User-Agent: GdeSvetBot/0.1 (+https://github.com/nuzhee/GdeSvet)`, timeout 20, follow_redirects.
- `find_links(html, base_url, pattern)`: все `<a href>`, `urljoin`, убрать `#…`, фильтр по регулярке, без повторов, порядок сохранить.
- `extract_text(html)`: удалить `script, style, nav, header, footer, aside, form, noscript`; для каждого `<p>`/`<li>` найти ближайшего родителя `article|div|section|main` и суммировать длину текста; вернуть `get_text("\n", strip=True)` родителя с наибольшей суммой.
- `fetch_source(client, source, known_urls)`: максимум 5 первых ссылок, уже известные URL пропускать.

### `pipeline/collector.py`

- `text_hash(text)`.
- `add_announcement(db, source, url, text) -> Announcement | None` — None, если хэш уже есть.
- `collect(db) -> int`: известные URL из БД, обойти `SOURCES`, ошибка источника → warning и дальше.
- `save_outages(db, ann, parsed) -> int`: очистить старые `ann.outages`; для каждого элемента и каждого названия из `areas` (или `["не указан"]`, если пусто) создать `Outage` с `area=areas.find(name)`, `area_raw=name`.
- `process_one(db, ann) -> bool`: `AIError` → `status="error"`, сохранить текст ошибки; успех → `status="processed"`, `error=None`.
- `process_pending(db, retry_errors=False) -> (ok, errors)`: батч до 20 объявлений со статусом `new` (и `error`, если `retry_errors`).
- `run_pipeline(retry_errors=False) -> CollectResult`.
- Команда `python -m pipeline.collector [collect|process|all] [--retry-errors]` запускается из `main/dev` и вызывает `init_db()`. По умолчанию запускается `all`.

### `main.py`

- `lifespan`: `init_db()`; если `COLLECT_INTERVAL_MIN > 0` и задан `LLM_API_KEY` — запустить фоновый цикл (`run_pipeline` под lock, лог результата, исключения ловить и логировать, `sleep`). Иначе — лог «фоновый сбор выключен». При остановке — `task.cancel()`.
- Статус: `effective_end = ends_at or starts_at + OPEN_ENDED_HOURS`; `planned` если now < starts_at, `active` если now < effective_end, иначе `finished`.
- Время в ответах API отдавать в `TZ` (`astimezone(TZ)`), не в UTC.
- Админ-доступ: заголовок `X-Admin-Token` == `ADMIN_TOKEN` (и токен не пустой), иначе 403.

Эндпоинты:

| Метод | Путь | Поведение |
|---|---|---|
| GET | `/health` | `SELECT 1`, `{"status":"ok","time":...}` |
| GET | `/api/areas` | справочник `list[AreaOut]` |
| GET | `/api/outages` | фильтры `utility`, `area`, `date` (YYYY-MM-DD), `active` (bool); см. ниже |
| GET | `/api/outages/{id}` | `OutageDetail`, 404 если нет |
| GET | `/api/stats` | счётчики active/planned по типам за последние 7 дней + объявления по статусам |
| POST | `/api/collect?retry_errors=false` | админ; запустить pipeline под lock, вернуть `CollectResult` |
| POST | `/api/announcements` | админ; добавить текст вручную (Telegram и т.п.), сразу разобрать, если есть ключ; 409 на дубль; ответ `{id, status, error, outages}` |

Логика `/api/outages` (сортировка по `starts_at`, `joinedload(announcement)` для `source_url`):
- без `date` и `active` — текущие и будущие (не `finished`), начало не раньше 7 дней назад;
- `date` — все, чьи интервалы `[starts_at, effective_end)` пересекают этот день по Бишкеку (в SQL грубый фильтр по `starts_at`, точное пересечение — в Python);
- `active=true` — только `active`.

Объём данных маленький, поэтому точная фильтрация по статусу в Python — нормально.

Фронтенд раздавать с того же сервера: `app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True))` **последней строкой**, чтобы не перекрыть `/api`.

### `seed.py`

`python -m backend.app.seed` из `main/dev` добавляет 11 демо-отключений всех четырёх типов относительно текущего часа без LLM. Среди них есть активные и будущие, плановые и аварийные, запись без `ends_at` и запись с микрорайоном вне справочника. Повторный запуск заменяет старые записи источника `demo`.

### `docker-compose.yml`

Только сервис `db`: `postgres:16`, user/password/db = `gdesvet`, порт 5432, volume `pgdata`.

---

## Frontend — базовый, без дизайна

Задача — рабочий интерфейс, не красота. Дизайн сделаем отдельно, поэтому разметку, стили и логику держать раздельно.

`index.html`:
- заголовок «GdeSvet» и подзаголовок;
- форма фильтров: тип (Все / ⚡ Свет / 💧 Вода / 🔥 Отопление / 🟡 Газ), микрорайон (select, заполняется из `/api/areas`), дата (`input type=date`), чекбокс «Только сейчас», кнопка «Сбросить»;
- строка статистики, блок ошибки;
- `#map` (высота ~60vh);
- таблица «Список отключений (N)»: тип, микрорайон, статус, начало, конец, причина, ссылка на источник;
- список «Без привязки к карте» (area = null).
- Leaflet CSS/JS с `unpkg.com/leaflet@1.9.4`.

`app.js`:
- карта с центром `[42.8746, 74.6122]`, zoom 12, тайлы OSM с атрибуцией;
- любое изменение фильтров → перезапрос `/api/outages`; сброс формы → перезапрос; автообновление каждые 5 минут;
- **один маркер на микрорайон** (`L.divIcon`): иконки типов отключений в нём; красная рамка, если хоть одно `active`; попап со списком отключений микрорайона (тип, авария, статус, время, причина, ссылка на источник);
- время форматировать через `Intl.DateTimeFormat("ru-RU", {timeZone: "Asia/Bishkek"})`;
- весь текст из API выводить через `escapeHtml`;
- ошибки загрузки показывать в блоке ошибки, а не в `alert`.

`style.css` — минимум: читаемые отступы, flex для фильтров, рамки таблицы, стиль маркера, красный цвет для статуса «Сейчас».

---

## Запуск

```bash
cd dev
docker compose up -d
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # вписать LLM_API_KEY и LLM_MODEL
cd ..
python -m backend.app.seed                         # демо-данные
python -m uvicorn backend.app.main:app --reload     # http://localhost:8000, документация /docs
```

## Порядок работы

1. Скелет: структура папок, `config`, `db`, `models`, `/health`, docker-compose.
2. `schemas`, `areas` + `areas.json`, `seed`.
3. API: `/api/areas`, `/api/outages`, `/api/outages/{id}`, `/api/stats`.
4. Фронтенд на демо-данных.
5. `pipeline/ai.py`, `pipeline/collector.py`, `POST /api/announcements`, `POST /api/collect`, фоновый цикл.
6. `pipeline/sources.py` (Kaktus).
7. README: быстрый старт, структура, API, как добавить источник и микрорайон.

## Как проверять

- После каждого шага приложение запускается без ошибок.
- `python -m backend.app.seed` из `main/dev` → на карте маркеры, в таблице записи, фильтры работают, консоль браузера без ошибок.
- Для проверки pipeline без настоящего ключа — поднять временный фейковый OpenAI-совместимый сервер (вне репозитория), который возвращает фиксированный JSON; проверить: время без зоны, `ends_at < starts_at`, пустые `areas`, названия вида «8-й микрорайон» и «мкр. Тунгуч».
- Повторный `POST /api/announcements` с тем же текстом → 409; без токена → 403.

## Чего не делать

- Не извлекать и не хранить улицы и номера домов.
- Не добавлять геокодер, авторизацию пользователей, кэш-сервисы, очереди, ORM-обёртки, тесты-фреймворки сверх необходимого.
- Не разносить код по дополнительным папкам и слоям сверх структуры выше.
- Не писать длинные многострочные комментарии и docstring'и.
