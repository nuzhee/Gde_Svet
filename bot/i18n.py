"""Переводы интерфейса и выбор языка чата."""

LANGUAGES = {"ru": "Русский", "en": "English", "ky": "Кыргызча"}
LANGUAGE_INDEX = {code: index for index, code in enumerate(LANGUAGES)}
selected_languages: dict[int, str] = {}

# Порядок переводов: русский, английский, кыргызский.
MESSAGES = {
    "welcome": ("Добро пожаловать в GdeSvet!", "Welcome to GdeSvet!", "GdeSvet'ке кош келиңиз!"),
    "welcome_hint": (
        "Открой «Мой район», чтобы выбрать район и получать уведомления.",
        "Open My area to choose an area and receive notifications.",
        "Районду тандап, билдирмелерди алуу үчүн «Менин районум» баскычын басыңыз.",
    ),
    "demo_mode": ("Тестовый режим", "Demo mode", "Сыноо режими"),
    "start": ("Старт", "Start", "Баштоо"),
    "my_area": ("Мой район", "My area", "Менин районум"),
    "outages": ("Отключения", "Outages", "Өчүрүүлөр"),
    "map": ("Открыть карту", "Open map", "Картаны ачуу"),
    "map_confirm": ("Перейти на сайт GdeSvet?", "Open the GdeSvet website?", "GdeSvet сайтына өтөсүзбү?"),
    "map_yes": ("Да", "Yes", "Ооба"),
    "map_no": ("Нет", "No", "Жок"),
    "map_cancelled": ("Переход отменён.", "Opening the website was cancelled.", "Сайтка өтүү жокко чыгарылды."),
    "language": ("Язык", "Language", "Тил"),
    "demo_new": ("Создать тестовое отключение", "Create a demo outage", "Сыноо өчүрүүсүн түзүү"),
    "demo_check": ("Проверить уведомления", "Check notifications", "Билдирмелерди текшерүү"),
    "next_areas": ("Ещё районы ›", "More areas ›", "Башка райондор ›"),
    "previous_areas": ("‹ Назад", "‹ Back", "‹ Артка"),
    "change_area": ("Сменить район", "Change area", "Районду өзгөртүү"),
    "unsubscribe": ("Отписаться", "Unsubscribe", "Жазылууну токтотуу"),
    "pick_language": ("Выбери язык.", "Choose a language.", "Тилди тандаңыз."),
    "language_saved": ("Язык выбран.", "Language updated.", "Тил тандалды."),
    "pick_area": ("Выбери район для уведомлений.", "Choose an area for notifications.", "Билдирмелер үчүн районду тандаңыз."),
    "unknown_area": ("район не указан", "area not specified", "район көрсөтүлгөн эмес"),
    "no_areas": ("Пока нет районов в справочнике.", "No areas are listed yet.", "Тизмеде азырынча райондор жок."),
    "areas_error": ("Не удалось загрузить список районов.", "Couldn't load the list of areas.", "Райондордун тизмеси жүктөлгөн жок."),
    "missing_area": (
        "Район не найден. Проверь название через /areas.",
        "Area not found. Check the name with /areas.",
        "Район табылган жок. Аталышын /areas буйругу менен текшериңиз.",
    ),
    "stale_area": (
        "Этот район больше не доступен. Открой «Мой район» ещё раз.",
        "This area is no longer available. Open My area again.",
        "Бул район мындан ары жеткиликсиз. «Менин районум» баскычын кайра басыңыз.",
    ),
    "subscription_hint": (
        "Укажи район после команды. Например, /subscribe Юг-2. Список районов — /areas.",
        "Add an area after the command, for example /subscribe Юг-2. Use /areas to see the list.",
        "Буйруктан кийин районду жазыңыз, мисалы /subscribe Юг-2. Тизмени /areas аркылуу көрүңүз.",
    ),
    "subscription_error": (
        "Не удалось загрузить подписку. Попробуй позже.",
        "Couldn't load your subscription. Try again later.",
        "Жазылуу жүктөлгөн жок. Кийинчерээк кайра аракет кылыңыз.",
    ),
    "save_error": (
        "Не удалось сохранить подписку. Попробуй позже.",
        "Couldn't save your subscription. Try again later.",
        "Жазылуу сакталган жок. Кийинчерээк кайра аракет кылыңыз.",
    ),
    "unsubscribe_error": (
        "Не удалось отменить подписку. Попробуй позже.",
        "Couldn't unsubscribe. Try again later.",
        "Жазылуу токтотулган жок. Кийинчерээк кайра аракет кылыңыз.",
    ),
    "unsubscribed": ("Подписка отключена.", "Subscription turned off.", "Жазылуу токтотулду."),
    "subscribed": (
        "Подписка на район «{area}» включена.",
        "You're subscribed to {area}.",
        "«{area}» районуна жазылуу иштетилди.",
    ),
    "area_status": (
        "Мой район: {area}\nУведомления включены.",
        "My area: {area}\nNotifications are on.",
        "Менин районум: {area}\nБилдирмелер күйгүзүлдү.",
    ),
    "outages_title": ("Отключения в Бишкеке", "Outages in Bishkek", "Бишкектеги өчүрүүлөр"),
    "outages_error": (
        "Не удалось загрузить отключения. Попробуй позже.",
        "Couldn't load outages. Try again later.",
        "Өчүрүүлөр жүктөлгөн жок. Кийинчерээк кайра аракет кылыңыз.",
    ),
    "no_outages": ("Пока нет опубликованных отключений.", "No outages have been published yet.", "Азырынча өчүрүүлөр жарыялана элек."),
    "no_area_outages": (
        "В этом районе пока нет опубликованных отключений.",
        "No outages have been published for this area.",
        "Бул райондо азырынча өчүрүүлөр жарыялана элек.",
    ),
    "new_outage": ("Новое отключение", "New outage", "Жаңы өчүрүү"),
    "no_notifications": ("Новых уведомлений нет.", "No new notifications.", "Жаңы билдирмелер жок."),
    "demo_only": (
        "Тестовые команды доступны при запуске с --demo.",
        "Test commands are available in --demo mode.",
        "Сыноо буйруктары --demo режими менен иштеткенде жеткиликтүү.",
    ),
    "demo_subscribe_first": (
        "Сначала выбери район кнопкой «Мой район».",
        "Choose an area from My area first.",
        "Адегенде «Менин районум» баскычы аркылуу район тандаңыз.",
    ),
    "electricity": ("Свет", "Electricity", "Электр жарыгы"),
    "water": ("Вода", "Water", "Суу"),
    "heating": ("Отопление", "Heating", "Жылуулук"),
    "gas": ("Газ", "Gas", "Газ"),
}

EMOJI = {
    "start": "🏠", "my_area": "📍", "outages": "📋", "language": "🌐", "demo_new": "🧪",
    "demo_check": "🔔", "change_area": "🔄", "unsubscribe": "🔕", "map": "🗺",
}


def chat_language(chat_id: int, hint: str | None = None) -> str:
    language = (hint or "").lower().split("-", 1)[0]
    if language in LANGUAGES:
        selected_languages.setdefault(chat_id, language)
    return selected_languages.get(chat_id, "ru")


def tr(lang: str, key: str, **values: str) -> str:
    return MESSAGES[key][LANGUAGE_INDEX[lang]].format(**values)


def button(lang: str, key: str) -> str:
    return f"{EMOJI[key]} {tr(lang, key)}"


def button_labels(key: str) -> set[str]:
    return {button(lang, key) for lang in LANGUAGES}
