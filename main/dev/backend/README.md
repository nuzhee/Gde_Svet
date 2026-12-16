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

Для геокодинга укажи `YANDEX_GEOCODER_KEY` в `backend/.env`.
Координаты новых объявлений сохраняются при сборе. После обновления из `main/dev`
можно пересчитать точки для актуальных и предстоящих отключений:

```bash
python -m backend.app.regeocode
```

Для просмотра статистики без записи координат добавь `--dry-run`. Миграция схемы выполняется при запуске команды.
