"""Кнопки меню и выбора района."""

from hashlib import sha256

from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from i18n import LANGUAGES, button, tr

AREAS_PER_PAGE = 8


def main_menu(lang: str, demo: bool) -> ReplyKeyboardMarkup:
    rows = [["my_area", "outages"], ["map"], ["start", "language"]]
    if demo:
        rows.extend([["demo_new"], ["demo_check"]])
    keyboard = [[KeyboardButton(text=button(lang, key)) for key in row] for row in rows]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True, is_persistent=True)


def menu_commands(lang: str) -> list[BotCommand]:
    return [
        BotCommand(command=key, description=tr(lang, key))
        for key in ("start", "my_area", "outages", "language")
    ]


def language_picker() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=name, callback_data=f"lang:{code}") for code, name in LANGUAGES.items()]
    ])


def area_key(name: str) -> str:
    return sha256(name.encode("utf-8")).hexdigest()[:16]


def area_picker(names: list[str], lang: str, page: int = 0) -> InlineKeyboardMarkup:
    last_page = max(0, (len(names) - 1) // AREAS_PER_PAGE)
    page = min(page, last_page)
    start = page * AREAS_PER_PAGE
    buttons = [
        InlineKeyboardButton(text=name, callback_data=f"area:pick:{area_key(name)}")
        for name in names[start:start + AREAS_PER_PAGE]
    ]
    rows = [buttons[index:index + 2] for index in range(0, len(buttons), 2)]
    navigation = []
    if page > 0:
        navigation.append(InlineKeyboardButton(text=tr(lang, "previous_areas"), callback_data=f"area:page:{page - 1}"))
    if page < last_page:
        navigation.append(InlineKeyboardButton(text=tr(lang, "next_areas"), callback_data=f"area:page:{page + 1}"))
    if navigation:
        rows.append(navigation)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_menu(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=button(lang, "change_area"), callback_data="area:page:0")],
        [InlineKeyboardButton(text=button(lang, "unsubscribe"), callback_data="area:unsubscribe")],
    ])
