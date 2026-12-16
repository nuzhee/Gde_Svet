# Сбор объявлений

Ветка `pipeline` → pull request в `dev`.

- `sources.py` содержит список источников и извлекает текст из HTML.
- `ai.py` отправляет текст модели. `schemas.py` проверяет ответ.
- `collector.py` отсеивает дубли, записывает данные и запускает фоновый сбор.

После [настройки окружения](../../README.md) запускай команды из `main/dev` с локальной базой данных.

```bash
python -m pipeline.collector --help
python -m pipeline.collector collect
python -m pipeline.collector process
```

`collect` сохраняет новые объявления. `process` отправляет их внешней модели при наличии `LLM_API_KEY` и `LLM_MODEL` в `backend/.env`. Для совместного запуска используй `python -m pipeline.collector all`.
