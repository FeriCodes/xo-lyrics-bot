import re
import html
import asyncio
import aiohttp
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable is not set. Please set it in your .env file.")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


def clean_title(text: str) -> str:
    # Remove any text within parentheses or brackets
    cleaned = re.sub(r"\(.*?\)|\[.*?\]", "", text)
    return cleaned.strip()


async def fetch_lyrics(artist: str, title: str) -> str | None:
    url = "https://lrclib.net/api/get"
    params = {
        "artist_name": artist,
        "track_name": title,
    }
    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params) as response:
            if response.status != 200:
                return None
            data = await response.json()
            return data.get("plainLyrics")


@dp.message(F.audio)
@dp.channel_post(F.audio)
async def handle_audio(message: Message):
    performer = message.audio.performer
    title = message.audio.title

    if not performer or not title:
        print("Missing metadata, skipping...")
        return

    cleaned_title = clean_title(title)
    lyrics = await fetch_lyrics(performer, cleaned_title)

    if not lyrics:
        print(f"Lyrics not found for: {performer} - {cleaned_title}")
        return

    safe_performer = html.escape(performer)
    safe_title = html.escape(cleaned_title)
    safe_lyrics = html.escape(lyrics)

    header = f"🎵 <b>{safe_title}</b>\n👤 <i>{safe_performer}</i>\n\n"

    # Trim lyrics before wrapping in HTML tags so we don't break closing tags
    max_lyrics_len = 4096 - len(header) - 50
    if len(safe_lyrics) > max_lyrics_len:
        safe_lyrics = safe_lyrics[:max_lyrics_len] + "..."

    full_text = f"{header}<blockquote expandable>{safe_lyrics}</blockquote>"

    await message.reply(full_text, parse_mode="HTML")


async def main():
    print("Bot is running...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
