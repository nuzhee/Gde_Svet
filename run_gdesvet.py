"""Запуск FastAPI, карты, фонового сбора и Telegram-бота."""
import argparse
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "main" / "dev"
HOST = "127.0.0.1"


def wait_for_api(server: subprocess.Popen, url: str) -> None:
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 30
    while server.poll() is None and time.monotonic() < deadline:
        try:
            with opener.open(f"{url}/health", timeout=1):
                return
        except (URLError, TimeoutError):
            time.sleep(0.25)
    raise RuntimeError("FastAPI не запустился. Проверьте вывод сервера и DATABASE_URL в main/dev/backend/.env.")


def stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-only", action="store_true", help="Запустить карту и API без Telegram")
    parser.add_argument("--port", type=int, default=8000, help="Локальный порт FastAPI")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("порт должен быть от 1 до 65535")

    env = os.environ.copy()
    bot_settings = dotenv_values(ROOT / "bot" / ".env") if not args.web_only else {}
    bot_token = env.get("TELEGRAM_BOT_TOKEN") or bot_settings.get("TELEGRAM_BOT_TOKEN")
    if not args.web_only and not bot_token:
        parser.error("укажите TELEGRAM_BOT_TOKEN в bot/.env или используйте --web-only")

    local_settings = dotenv_values(APP_DIR / "backend" / ".env")
    admin_token = env.get("ADMIN_TOKEN", local_settings.get("ADMIN_TOKEN") or "")
    if admin_token in {"", "change-me", "replace-with-a-random-secret"}:
        admin_token = secrets.token_urlsafe(32)

    url = f"http://{HOST}:{args.port}"
    env.update(ADMIN_TOKEN=admin_token, PYTHONUNBUFFERED="1")
    processes = []
    try:
        with socket.socket() as probe:
            probe.bind((HOST, args.port))
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", HOST, "--port", str(args.port)],
            cwd=APP_DIR,
            env=env,
        )
        processes.append(server)
        wait_for_api(server, url)
        print(f"Карта открывается по адресу {url}/", flush=True)
        if not args.web_only:
            bot_env = {
                **env, "TELEGRAM_BOT_TOKEN": bot_token, "BACKEND_URL": url,
                "BACKEND_ADMIN_TOKEN": admin_token, "BOT_NOTIFICATIONS": "1",
            }
            processes.append(subprocess.Popen([sys.executable, "bot/main.py"], cwd=ROOT, env=bot_env))

        while all(process.poll() is None for process in processes):
            time.sleep(0.25)
        print("Один из процессов завершился. Проверьте его вывод.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        for process in reversed(processes):
            stop(process)


if __name__ == "__main__":
    raise SystemExit(main())
