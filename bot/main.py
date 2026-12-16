import argparse
import asyncio
import logging
import os
from datetime import datetime
from pathlib import Path

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BotCommandScopeAllPrivateChats, CallbackQuery, FSInputFile, MenuButtonCommands, Message
from dotenv import load_dotenv

from backend import Backend
from demo import DemoAPI
from i18n import LANGUAGES, button_labels, chat_language, selected_languages, tr
from keyboards import area_key, area_picker, language_picker, main_menu, menu_commands, subscription_menu

load_dotenv(Path(__file__).with_name(".env"))
WELCOME_IMAGE = Path(__file__).with_name("welcome.png")
dp = Dispatcher()
log = logging.getLogger(__name__)
UTILITY_ICONS = {"electricity": "⚡", "water": "💧", "heating": "♨️", "gas": "🔥"}
API_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError)


def message_language(message: Message) -> str:
    hint = message.from_user.language_code if message.from_user else None
    return chat_language(message.chat.id, hint)


@dp.message(F.chat.type == "private", F.text.in_(button_labels("start")))
@dp.message(CommandStart())
async def start(message: Message, demo: DemoAPI | None = None):
    lang = message_language(message)
    prefix = "🧪 " + tr(lang, "demo_mode") + "\n\n" if demo else ""
    await message.answer_photo(
        photo=FSInputFile(WELCOME_IMAGE),
        caption=prefix + "👋 " + tr(lang, "welcome") + "\n" + tr(lang, "welcome_hint"),
        reply_markup=main_menu(lang, demo is not None),
    )


@dp.message(F.chat.type == "private", F.text.in_(button_labels("map")))
async def show_map(message: Message):
    await message.answer(tr(message_language(message), "map_coming_soon"))


@dp.message(F.chat.type == "private", F.text.in_(button_labels("language")))
@dp.message(F.chat.type == "private", Command("language"))
async def show_language_picker(message: Message):
    await message.answer(tr(message_language(message), "pick_language"), reply_markup=language_picker())


@dp.callback_query(F.message.chat.type == "private", F.data.in_({f"lang:{code}" for code in LANGUAGES}))
async def choose_language(query: CallbackQuery, demo: DemoAPI | None = None):
    message = query.message
    if not isinstance(message, Message):
        await query.answer()
        return
    lang = query.data.split(":", 1)[1]
    selected_languages[message.chat.id] = lang
    await query.answer()
    await message.answer("✅ " + tr(lang, "language_saved"), reply_markup=main_menu(lang, demo is not None))


def format_outage(event: dict, lang: str) -> str:
    kind = event["utility"]
    utility = f"{UTILITY_ICONS[kind]} {tr(lang, kind)}" if kind in UTILITY_ICONS else kind
    area = event.get("area") or event.get("area_raw") or tr(lang, "unknown_area")
    start_time = datetime.fromisoformat(event["starts_at"])
    date_format = "%d.%m" if event.get("date_only") else "%d.%m, %H:%M"
    return f"{utility} · {area[:200]} · {start_time.strftime(date_format)}"


@dp.message(F.text.in_(button_labels("outages")))
@dp.message(Command("outages"))
async def outages(message: Message, backend: Backend):
    lang = message_language(message)
    try:
        rows = [format_outage(event, lang) for event in (await backend.outages())[:5]]
    except API_ERRORS:
        await message.answer(tr(lang, "outages_error"))
        return

    if not rows:
        await message.answer(tr(lang, "no_outages"))
        return
    await message.answer("📋 " + tr(lang, "outages_title") + "\n\n" + "\n".join(rows))


async def show_picker(message: Message, backend: Backend, lang: str, *, page: int | None = None):
    try:
        names = await backend.areas()
    except API_ERRORS:
        await message.answer(tr(lang, "areas_error"))
        return
    if not names:
        await message.answer(tr(lang, "no_areas"))
        return
    reply = message.answer if page is None else message.edit_text
    await reply("📍 " + tr(lang, "pick_area"), reply_markup=area_picker(names, lang, page or 0))


async def area_panel(backend: Backend, area: str, lang: str) -> str:
    header = "📍 " + tr(lang, "area_status", area=area)
    try:
        rows = [format_outage(event, lang) for event in (await backend.outages(area))[:5]]
    except API_ERRORS:
        return header + "\n\n" + tr(lang, "outages_error")
    return header + "\n\n" + ("\n".join(rows) if rows else tr(lang, "no_area_outages"))


@dp.message(F.chat.type == "private", F.text.in_(button_labels("my_area")))
@dp.message(F.chat.type == "private", Command("my_area"))
async def my_area(message: Message, backend: Backend):
    lang = message_language(message)
    try:
        area = await backend.subscription_area(message.chat.id)
    except API_ERRORS:
        await message.answer(tr(lang, "subscription_error"))
        return
    if area is None:
        await show_picker(message, backend, lang)
    else:
        await message.answer(await area_panel(backend, area, lang), reply_markup=subscription_menu(lang))


@dp.callback_query(F.message.chat.type == "private", F.data.regexp(r"^area:page:\d+$"))
async def change_area_page(query: CallbackQuery, backend: Backend):
    await query.answer()
    if isinstance(query.message, Message):
        lang = chat_language(query.message.chat.id, query.from_user.language_code)
        await show_picker(query.message, backend, lang, page=int(query.data.rsplit(":", 1)[-1]))


@dp.callback_query(F.message.chat.type == "private", F.data.startswith("area:pick:"))
async def pick_area(query: CallbackQuery, backend: Backend):
    await query.answer()
    message = query.message
    if not isinstance(message, Message):
        return
    lang = chat_language(message.chat.id, query.from_user.language_code)
    key = query.data.rsplit(":", 1)[-1]
    try:
        area = next((name for name in await backend.areas() if area_key(name) == key), None)
        if area is None:
            await message.answer(tr(lang, "stale_area"))
            return
        await backend.subscribe(message.chat.id, area)
    except API_ERRORS:
        await message.answer(tr(lang, "save_error"))
        return
    await message.edit_text(await area_panel(backend, area, lang), reply_markup=subscription_menu(lang))


@dp.message(Command("areas"))
async def areas(message: Message, backend: Backend):
    lang = message_language(message)
    try:
        names = await backend.areas()
        text = ", ".join(names)
    except API_ERRORS:
        await message.answer(tr(lang, "areas_error"))
        return
    await message.answer(text or tr(lang, "no_areas"))


@dp.message(F.chat.type == "private", Command("subscribe"))
async def subscribe(message: Message, command: CommandObject, backend: Backend):
    lang = message_language(message)
    requested = (command.args or "").strip().casefold()
    if not requested:
        await message.answer(tr(lang, "subscription_hint"))
        return
    try:
        area = next((name for name in await backend.areas() if name.casefold() == requested), None)
        if area is None:
            await message.answer(tr(lang, "missing_area"))
            return
        await backend.subscribe(message.chat.id, area)
    except API_ERRORS:
        await message.answer(tr(lang, "save_error"))
        return
    await message.answer(tr(lang, "subscribed", area=area))


@dp.message(F.chat.type == "private", Command("unsubscribe"))
async def unsubscribe(message: Message, backend: Backend, *, edit: bool = False, lang: str | None = None):
    lang = lang or message_language(message)
    try:
        await backend.unsubscribe(message.chat.id)
    except API_ERRORS:
        await message.answer(tr(lang, "unsubscribe_error"))
        return
    reply = message.edit_text if edit else message.answer
    await reply(tr(lang, "unsubscribed"))


@dp.callback_query(F.message.chat.type == "private", F.data == "area:unsubscribe")
async def unsubscribe_button(query: CallbackQuery, backend: Backend):
    await query.answer()
    if isinstance(query.message, Message):
        lang = chat_language(query.message.chat.id, query.from_user.language_code)
        await unsubscribe(query.message, backend, edit=True, lang=lang)


async def deliver_notifications(
    bot: Bot,
    backend: Backend,
    chat_id: int | None = None,
    *,
    awaiting_ack: set[tuple[int, int]] | None = None,
) -> int:
    count = 0
    pending = await backend.pending()
    if awaiting_ack is not None and chat_id is None:
        awaiting_ack.intersection_update((item["chat_id"], item["outage"]["id"]) for item in pending)
    for item in pending:
        recipient = item["chat_id"]
        if chat_id is not None and recipient != chat_id:
            continue
        event = item["outage"]
        delivery = recipient, event["id"]
        if awaiting_ack is not None and delivery in awaiting_ack:
            await backend.acknowledge(*delivery)
            awaiting_ack.remove(delivery)
            continue
        lang = chat_language(recipient)
        try:
            await bot.send_message(recipient, "🔔 " + tr(lang, "new_outage") + "\n" + format_outage(event, lang))
        except TelegramAPIError:
            log.warning("Telegram не принял уведомление")
            continue
        if awaiting_ack is not None:
            awaiting_ack.add(delivery)
        await backend.acknowledge(*delivery)
        if awaiting_ack is not None:
            awaiting_ack.remove(delivery)
        count += 1
    return count


DEMO_NEW_BUTTONS = button_labels("demo_new")


@dp.message(F.chat.type == "private", F.text.in_(DEMO_NEW_BUTTONS | button_labels("demo_check")))
@dp.message(F.chat.type == "private", Command("demo_new", "demo_check"))
async def demo_command(
    message: Message, bot: Bot, backend: Backend, demo: DemoAPI | None, command: CommandObject | None = None
):
    lang = message_language(message)
    if demo is None:
        await message.answer(tr(lang, "demo_only"))
        return
    create = command.command == "demo_new" if command else message.text in DEMO_NEW_BUTTONS
    async with demo.notification_lock:
        if create:
            area = await backend.subscription_area(message.chat.id)
            if area is None:
                await message.answer(tr(lang, "demo_subscribe_first"))
                return
            demo.add_outage(area)
        if not await deliver_notifications(bot, backend, message.chat.id):
            await message.answer(tr(lang, "no_notifications"))


async def notification_loop(bot: Bot, backend: Backend):
    awaiting_ack: set[tuple[int, int]] = set()
    while True:
        try:
            await deliver_notifications(bot, backend, awaiting_ack=awaiting_ack)
        except API_ERRORS:
            log.warning("Не удалось проверить новые отключения")
        await asyncio.sleep(60)


def backend_client(demo: DemoAPI | None = None) -> httpx.AsyncClient:
    backend_url = (os.getenv("BACKEND_URL") or "http://127.0.0.1:8000").rstrip("/")
    admin_token = os.getenv("BACKEND_ADMIN_TOKEN")
    headers = {"X-Admin-Token": admin_token} if admin_token and demo is None else {}
    return httpx.AsyncClient(
        base_url="http://demo.local" if demo else backend_url,
        transport=httpx.MockTransport(demo.request) if demo else None,
        headers=headers,
        timeout=5,
    )


async def check_backend() -> bool:
    try:
        async with backend_client() as client:
            return await Backend(client).check()
    except ImportError:
        print("FAIL — не удалось настроить HTTP-клиент. Проверь зависимости для настроенного прокси.")
        return False


async def register_telegram_menu(bot: Bot) -> None:
    scope = BotCommandScopeAllPrivateChats()
    try:
        await bot.set_my_commands(menu_commands("ru"), scope=scope)
        for lang in LANGUAGES:
            await bot.set_my_commands(menu_commands(lang), scope=scope, language_code=lang)
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except TelegramAPIError:
        log.warning("Не удалось обновить меню команд Telegram", exc_info=False)


async def main(demo_mode: bool = False):
    demo = DemoAPI() if demo_mode else None
    async with backend_client(demo) as client, Bot(token=os.environ["TELEGRAM_BOT_TOKEN"]) as bot:
        await register_telegram_menu(bot)
        backend = Backend(client)
        worker = None
        if demo is None and os.getenv("BOT_NOTIFICATIONS") == "1":
            worker = asyncio.create_task(notification_loop(bot, backend))
        try:
            await dp.start_polling(bot, close_bot_session=False, backend=backend, demo=demo)
        finally:
            if worker:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Telegram-бот GdeSvet")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Использовать тестовый API")
    mode.add_argument("--check-backend", action="store_true", help="Проверить доступность API без запуска бота")
    args = parser.parse_args()
    if args.check_backend:
        raise SystemExit(0 if asyncio.run(check_backend()) else 1)
    asyncio.run(main(args.demo))
