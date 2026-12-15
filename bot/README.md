# GdeSvet Telegram bot

Local setup: copy `.env.example` to `.env`, set the bot token, install `pip install -r requirements.txt`, run `python main.py`.

Railway: deploy this branch as a separate service with root directory `/bot`, set `TELEGRAM_BOT_TOKEN` in Variables, use one replica. The Dockerfile starts long polling. Stop local polling before deploying. No public domain needed.

Current version is a greeting smoke test only. Subscriptions, backend integration and notifications are not implemented yet. Never commit the token.
