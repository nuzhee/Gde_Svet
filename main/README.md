# GdeSvet

Веб-платформа мониторинга коммунальных отключений в Бишкеке (Hack Bishkek 2026).
Собирает объявления, разбирает их внешней LLM и показывает отключения света, воды, отопления и газа
на карте **с точностью до микрорайона**. Улицы и номера домов не хранятся.

## Быстрый старт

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

Без `LLM_API_KEY` приложение работает на демо-данных, фоновый сбор выключен.

## Структура

```
dev/
├── docker-compose.yml      # только PostgreSQL
├── backend/app/
│   ├── main.py             # API, статика фронтенда и запуск фонового сбора
│   ├── config.py           # настройки из .env
│   ├── db.py, models.py    # SQLAlchemy
│   ├── schemas.py          # Pydantic-схемы API
│   ├── areas.py/.json      # справочник микрорайонов
│   └── seed.py             # демо-данные
├── pipeline/
│   ├── sources.py          # источники и разбор HTML
│   ├── ai.py               # промпт и вызов LLM
│   ├── schemas.py          # схемы ответа LLM и результата сбора
│   └── collector.py        # фоновый сбор, запись в БД и CLI
└── frontend/               # index.html, style.css, app.js (Leaflet)
```

Поток данных: источники → `announcements` (`new`) → LLM → проверка Pydantic → `areas.find()` → `outages` → `/api/outages` → карта.

## API

| Метод | Путь | Описание |
|---|---|---|
| GET | `/health` | проверка БД |
| GET | `/api/areas` | справочник микрорайонов с координатами |
| GET | `/api/outages` | фильтры `utility`, `area`, `date=YYYY-MM-DD`, `active=true` |
| GET | `/api/outages/{id}` | отключение с исходным текстом |
| GET | `/api/stats` | счётчики active/planned за 7 дней и объявления по статусам |
| POST | `/api/collect?retry_errors=false` | запустить pipeline (админ) |
| POST | `/api/announcements` | добавить текст вручную (админ), 409 на дубль |

Админ-запросы требуют заголовок `X-Admin-Token` со значением `ADMIN_TOKEN`.

```bash
curl -X POST localhost:8000/api/announcements -H "X-Admin-Token: change-me" \
  -H "Content-Type: application/json" -d '{"text": "Текст объявления…", "source": "telegram"}'
```

Статус отключения считается на лету: `planned` до начала, `active` до окончания, затем `finished`.
Если `ends_at` не указан, отключение считается активным `OPEN_ENDED_HOURS` часов.

## CLI

Запускать из `main/dev`.

```bash
python -m pipeline.collector all
```

Команды `collect` и `process` запускают сбор и разбор по отдельности. Флаг `--retry-errors` включает повторную обработку объявлений со статусом `error`.

Для проверки одного объявления без БД запустите команду из `main/dev`.

```bash
python -m pipeline.sources --url https://www.gazprom.kg/consumers/news/543 --parse
```

На Windows для загрузки динамических страниц Газпрома используется установленный Microsoft Edge. При запуске на Linux вне Docker установите браузер командой `python -m playwright install --with-deps chromium`.

В `/api/outages` флаг `date_only` означает, что источник указал дни и время неизвестно. `starts_at` задаёт начало первого дня, `ends_at` — начало дня после окончания. При старте на PostgreSQL бэкенд добавляет колонку к существующей таблице.

## Как добавить источник

В `pipeline/sources.py` добавить `Source(key, list_url, link_pattern)` в `SOURCES` и указать страницу-список и регулярное выражение для ссылок на объявления.
Разбор текста объявления находится в `read_notice`.

## Как добавить микрорайон

Дописать объект в `app/areas.json`: `{"name": "...", "aliases": ["..."], "lat": 0.0, "lon": 0.0}`.
Названия нормализуются (`8-й микрорайон`, `мкр 8`, `8 мкр` — одно и то же), алиасы нужны только для разных названий.

> ⚠️ Координаты в `areas.json` **приблизительные** — их нужно сверить вручную по карте.
