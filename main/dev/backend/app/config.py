"""Настройки приложения из .env и переменных окружения."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"


def _load_env(path: Path) -> None:
    # Переменные окружения важнее файла, поэтому setdefault
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env(BACKEND_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://gdesvet:gdesvet@localhost:5432/gdesvet")
# Хостинги выдают postgresql://, а у нас драйвер psycopg 3
if DATABASE_URL.startswith(("postgres://", "postgresql://")):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.split("://", 1)[1]
LLM_API_URL = (os.getenv("LLM_API_URL", "").strip() or "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
YANDEX_GEOCODER_KEY = os.getenv("YANDEX_GEOCODER_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "")
LLM_TIMEOUT_SEC = int(os.getenv("LLM_TIMEOUT_SEC", "60"))
COLLECT_INTERVAL_MIN = int(os.getenv("COLLECT_INTERVAL_MIN", "30"))
OUTAGE_NOTICE_URLS = tuple(dict.fromkeys(os.getenv("OUTAGE_NOTICE_URLS", "").split()))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
OPEN_ENDED_HOURS = int(os.getenv("OPEN_ENDED_HOURS", "12"))
TZ = ZoneInfo("Asia/Bishkek")
