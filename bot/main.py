import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

load_dotenv()
dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Добро пожаловать в GdeSvet!\n"
        "Узнавайте об отключениях в вашем районе."
    )


async def main():
    async with Bot(token=os.environ["TELEGRAM_BOT_TOKEN"]) as bot:
        await dp.start_polling(bot, close_bot_session=False)


if __name__ == "__main__":
    asyncio.run(main())
