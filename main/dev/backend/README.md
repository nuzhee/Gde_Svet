# Бэкенд

Ветка `backend` → pull request в `dev`.

- `app/main.py` обрабатывает HTTP-запросы и раздаёт фронтенд.
- `app/db.py` и `app/models.py` отвечают за соединение с PostgreSQL и таблицы.
- `app/schemas.py` описывает запросы и ответы API. Схемы разбора объявлений находятся в [pipeline](../pipeline/).

После [настройки окружения](../../README.md) запускай сервер из `main/dev`

```bash
python -m uvicorn backend.app.main:app --reload
```

Проверь [связь с БД](http://localhost:8000/health) и [документацию API](http://localhost:8000/docs).
