# GdeSvet

Карта отключений света, воды, отопления и газа в Бишкеке..

[Запуск проекта и описание API](main/README.md) · [Исходный код](main/dev/)

## Локальный запуск

Запусти PostgreSQL и укажи `DATABASE_URL` в `main/dev/backend/.env`. Для фонового сбора заполни `LLM_API_KEY` и `LLM_MODEL` и задай `COLLECT_INTERVAL_MIN` больше нуля. В `bot/.env` укажи `TELEGRAM_BOT_TOKEN`.

```powershell
python -m pip install -r main/dev/backend/requirements.txt -r bot/requirements.txt
python run_gdesvet.py
```

Карта и API доступны на [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Бот использует этот же API для подписок и уведомлений. Остановить оба процесса можно через Ctrl+C. Для запуска карты и API без Telegram добавь `--web-only`.

## Работа с ветками

| Ветка | Где работать | Куда направить pull request |
| --- | --- | --- |
| `pipeline` | [Сбор и разбор объявлений](main/dev/pipeline/) | `dev` |
| `backend` | [FastAPI и база данных](main/dev/backend/) | `dev` |
| `frontend` | [Карта и интерфейс](main/dev/frontend/) | `dev` |
| `dev` | Совместная проверка всех модулей | `main` |
| `main` | Стабильная версия | — |

Каждая рабочая ветка содержит весь проект. Инструкции по запуску в `main/README.md` начинаются из папки `main/`.

Перед началом работы получи обновления и переключись на свою ветку. Например, для бэкенда из корня репозитория выполни

```bash
git fetch origin
git switch backend
git pull --ff-only
```

При создании pull request на GitHub выбери **base** `dev` и **compare** `backend`. Для других модулей укажи свою рабочую ветку в **compare**.
