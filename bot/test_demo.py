from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, SendPhoto
from aiogram.types import Update

from backend import Backend
from demo import DemoAPI
from i18n import button, selected_languages, tr
from keyboards import AREAS_PER_PAGE
from main import AI_CHAT_BUTTON, deliver_notifications, dp, format_outage, register_telegram_menu

START = button("ru", "start")
MY_AREA = button("ru", "my_area")
OUTAGES = button("ru", "outages")
MAP = button("ru", "map")
LANGUAGE = button("ru", "language")
DEMO_NEW = button("ru", "demo_new")
DEMO_CHECK = button("ru", "demo_check")


class DemoTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        languages = patch.dict(selected_languages, clear=True)
        languages.start()
        self.addCleanup(languages.stop)
        self.demo = DemoAPI()
        self.bot = Bot("123456:test-token")
        self.addAsyncCleanup(self.bot.session.close)
        client = httpx.AsyncClient(base_url="http://demo.local", transport=httpx.MockTransport(self.demo.request))
        self.addAsyncCleanup(client.aclose)
        self.backend = Backend(client)

    async def dispatch(self, *, text: str = "", callback: str | None = None, chat_id: int = 10):
        person = {"id": chat_id, "is_bot": False, "first_name": "Test"}
        message = {
            "message_id": 1,
            "date": datetime.now(timezone.utc),
            "chat": {"id": chat_id, "type": "private"},
            "from": person,
            "text": text,
        }
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        event = {"message": message} if callback is None else {
            "callback_query": {
                "id": "1", "from": person, "message": message, "chat_instance": "test", "data": callback,
            }
        }
        update = Update.model_validate({
            "update_id": 1,
            **event,
        })
        with patch.object(Bot, "__call__", new_callable=AsyncMock) as send:
            await dp.feed_update(self.bot, update, backend=self.backend, demo=self.demo)
        return [call.args[0] for call in send.await_args_list if not isinstance(call.args[0], AnswerCallbackQuery)]

    async def command(self, text: str) -> list[str]:
        return [method.caption if isinstance(method, SendPhoto) else method.text for method in await self.dispatch(text=text)]

    @staticmethod
    def callback_for(method, label: str) -> str:
        return next(
            button.callback_data
            for row in method.reply_markup.inline_keyboard
            for button in row
            if button.text == label
        )

    async def test_subscribe_deliver_once_and_unsubscribe(self):
        self.assertIn("Тестовый режим", (await self.command("/start"))[0])
        self.assertIn("Юг-2", (await self.command("/areas"))[0])
        self.assertIn("Вода", (await self.command("/outages"))[0])
        self.assertIn("включена", (await self.command("/subscribe юг-2"))[0])
        self.assertEqual(await self.command("/demo_check"), ["Новых уведомлений нет."])

        messages = await self.command("/demo_new")
        self.assertEqual(len(messages), 1)
        self.assertIn("Новое отключение", messages[0])
        self.assertIn("Юг-2", messages[0])
        self.assertEqual(await self.command("/demo_check"), ["Новых уведомлений нет."])

        self.assertEqual(await self.command("/unsubscribe"), ["Подписка отключена."])
        self.demo.add_outage("Юг-2")
        self.assertEqual(await self.command("/demo_check"), ["Новых уведомлений нет."])

    async def test_unknown_area_and_unrelated_outage(self):
        self.assertIn("Район не найден", (await self.command("/subscribe неизвестный"))[0])
        self.assertIn("Сначала выбери район", (await self.command("/demo_new"))[0])
        await self.command("/subscribe Джал")
        self.demo.add_outage("Юг-2")
        self.assertEqual(await self.command("/demo_check"), ["Новых уведомлений нет."])

    async def test_all_demo_steps_work_with_buttons(self):
        start, = await self.dispatch(text="/start")
        self.assertIsInstance(start, SendPhoto)
        self.assertEqual(start.photo.path.name, "welcome.png")
        self.assertTrue(start.photo.path.is_file())
        self.assertEqual([button.text for row in start.reply_markup.keyboard for button in row],
                         [MY_AREA, OUTAGES, MAP, AI_CHAT_BUTTON, START, LANGUAGE, DEMO_NEW, DEMO_CHECK])
        prompt, = await self.dispatch(text=MAP)
        self.assertIn("https://gdesvet.up.railway.app/", prompt.text)
        yes, no = prompt.reply_markup.inline_keyboard[0]
        self.assertEqual((yes.text, yes.url), ("Да", "https://gdesvet.up.railway.app/"))
        self.assertEqual(no.text, "Нет")
        cancelled, = await self.dispatch(callback=no.callback_data)
        self.assertEqual(cancelled.text, "Переход отменён.")
        self.assertIsNone(cancelled.reply_markup)
        restarted, = await self.dispatch(text=START)
        self.assertIsInstance(restarted, SendPhoto)
        self.assertEqual(restarted.caption, start.caption)
        self.assertEqual(restarted.reply_markup, start.reply_markup)
        picker, = await self.dispatch(text=MY_AREA)
        selected, = await self.dispatch(callback=self.callback_for(picker, "Юг-2"))
        self.assertIn("Мой район: Юг-2", selected.text)
        self.assertIn("Уведомления включены", selected.text)
        self.assertIn("Вода", (await self.command(MY_AREA))[0])
        self.assertIn("Вода", (await self.command(OUTAGES))[0])

        new = await self.command(DEMO_NEW)
        self.assertEqual(len(new), 1)
        self.assertIn("Новое отключение", new[0])
        self.assertEqual(await self.command(DEMO_CHECK), ["Новых уведомлений нет."])

        picker, = await self.dispatch(callback=self.callback_for(selected, button("ru", "change_area")))
        selected, = await self.dispatch(callback=self.callback_for(picker, "Джал"))
        self.assertIn("Мой район: Джал", selected.text)
        self.assertNotIn("Юг-2", selected.text)
        result, = await self.dispatch(callback=self.callback_for(selected, button("ru", "unsubscribe")))
        self.assertEqual(result.text, "Подписка отключена.")
        self.demo.add_outage("Джал")
        self.assertEqual(await self.command(DEMO_CHECK), ["Новых уведомлений нет."])

    async def test_area_picker_next_page(self):
        names = [f"Название района {index}" for index in range(AREAS_PER_PAGE + 1)]
        with patch("demo.AREAS", names):
            first, = await self.dispatch(text=MY_AREA)
            last, = await self.dispatch(callback=self.callback_for(first, "Ещё районы ›"))
            selected, = await self.dispatch(callback=self.callback_for(last, names[-1]))
            self.assertIn(names[-1], selected.text)

    async def test_language_switch_updates_menu_and_notifications(self):
        menu, = await self.dispatch(text=LANGUAGE)
        self.assertEqual([b.text for b in menu.reply_markup.inline_keyboard[0]],
                         ["Русский", "English", "Кыргызча"])
        english, = await self.dispatch(callback=self.callback_for(menu, "English"))
        self.assertIn("Language updated", english.text)
        self.assertIn(button("en", "my_area"), [b.text for row in english.reply_markup.keyboard for b in row])
        self.assertIn("Welcome to GdeSvet", (await self.command(button("en", "start")))[0])
        self.assertIn(tr("en", "map_confirm"), (await self.command(button("en", "map")))[0])
        picker, = await self.dispatch(text=button("en", "my_area"))
        self.assertIn("Choose an area", picker.text)
        selected, = await self.dispatch(callback=self.callback_for(picker, "Юг-2"))
        self.assertIn("My area: Юг-2", selected.text)

        new, = await self.dispatch(text=button("en", "demo_new"))
        self.assertIn("🔔 New outage", new.text)
        self.assertIn("💧 Water", new.text)
        self.assertEqual(await self.command(button("en", "demo_check")), [tr("en", "no_notifications")])

        menu, = await self.dispatch(text=button("en", "language"))
        kyrgyz, = await self.dispatch(callback=self.callback_for(menu, "Кыргызча"))
        self.assertIn("Тил тандалды", kyrgyz.text)
        self.assertIn("кош келиңиз", (await self.command(button("ky", "start")))[0])
        self.assertIn(tr("ky", "map_confirm"), (await self.command(button("ky", "map")))[0])
        area, = await self.dispatch(text=button("ky", "my_area"))
        self.assertIn("Менин районум: Юг-2", area.text)
        new, = await self.dispatch(text=button("ky", "demo_new"))
        self.assertIn("🔔 Жаңы өчүрүү", new.text)
        self.assertIn("💧 Суу", new.text)

        menu, = await self.dispatch(text=button("ky", "language"))
        russian, = await self.dispatch(callback=self.callback_for(menu, "Русский"))
        self.assertIn("Язык выбран", russian.text)
        self.assertIn("Мой район: Юг-2", (await self.command(MY_AREA))[0])

        another_chat, = await self.dispatch(text="/start", chat_id=11)
        self.assertIn("Добро пожаловать", another_chat.caption)

    async def test_backend_check_reports_missing_private_endpoint(self):
        def without_notifications(request):
            if request.url.path == "/api/bot/notifications/pending":
                return httpx.Response(404)
            return self.demo.request(request)

        output = StringIO()
        async with httpx.AsyncClient(base_url="http://demo.local", transport=httpx.MockTransport(without_notifications)) as client:
            with redirect_stdout(output):
                self.assertFalse(await Backend(client).check())
        self.assertIn("OK   /api/areas", output.getvalue())
        self.assertIn("FAIL /api/bot/notifications/pending — HTTP 404", output.getvalue())

    async def test_telegram_command_menu_has_start_in_each_language(self):
        bot = AsyncMock(spec=Bot)
        await register_telegram_menu(bot)
        self.assertEqual(
            [call.kwargs.get("language_code") for call in bot.set_my_commands.await_args_list],
            [None, "ru", "en", "ky"],
        )
        self.assertEqual(
            [call.args[0][0].command for call in bot.set_my_commands.await_args_list],
            ["start"] * 4,
        )
        bot.set_chat_menu_button.assert_awaited_once()

    def test_outage_ranges(self):
        event = dict(utility="gas", starts_at="2026-12-15T00:00:00+06:00",
                     ends_at="2026-12-18T00:00:00+06:00", date_only=True)
        self.assertIn("15.12–17.12", format_outage(event, "ru"))
        event.update(ends_at="2026-12-16T00:00:00+06:00")
        self.assertTrue(format_outage(event, "en").endswith("15.12"))
        event.update(date_only=False, starts_at="2026-12-15T23:00:00+06:00")
        self.assertIn("15.12, 23:00–16.12, 00:00", format_outage(event, "ky"))

    async def test_failed_acknowledgement_does_not_resend_in_same_process(self):
        await self.backend.subscribe(10, "Юг-2")
        await self.backend.subscribe(11, "Юг-2")
        self.demo.add_outage("Юг-2")
        awaiting_ack = set()
        bot = AsyncMock()
        acknowledge = self.backend.acknowledge

        async def temporary_failure(*args):
            if args[0] == 10:
                raise httpx.ReadTimeout("Test")
            await acknowledge(*args)

        with patch.object(self.backend, "acknowledge", side_effect=temporary_failure):
            with self.assertRaises(httpx.ReadTimeout):
                await deliver_notifications(bot, self.backend, awaiting_ack=awaiting_ack)

        self.assertEqual(len(awaiting_ack), 1)
        await deliver_notifications(bot, self.backend, awaiting_ack=awaiting_ack)
        self.assertCountEqual([call.args[0] for call in bot.send_message.await_args_list], [10, 11])
        self.assertEqual(await self.backend.pending(), [])
        self.assertEqual(awaiting_ack, set())
