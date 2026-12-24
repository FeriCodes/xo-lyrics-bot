import asyncio
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher
from aiogram.types import Message

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable is not set. Please set it in your .env file.")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


@dp.message()
@dp.channel_post()
async def handle_audio(message: Message):
    if message.audio:
        print("Performer:", message.audio.performer)
        print("Title:", message.audio.title)
        print("File name:", message.audio.file_name)
        print("-" * 30)


async def main():
    print("Bot is running...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())