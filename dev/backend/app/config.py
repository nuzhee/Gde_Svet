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
LLM_API_URL = os.getenv("LLM_API_URL", "https://api.openai.com/v1").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_TIMEOUT_SEC = int(os.getenv("LLM_TIMEOUT_SEC", "60"))
COLLECT_INTERVAL_MIN = int(os.getenv("COLLECT_INTERVAL_MIN", "30"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
OPEN_ENDED_HOURS = int(os.getenv("OPEN_ENDED_HOURS", "12"))
TZ = ZoneInfo("Asia/Bishkek")
