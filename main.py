import re
import html
import asyncio
import aiohttp
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart
from google import genai

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable is not set. Please set it in your .env file.")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("GEMINI_API_KEY environment variable is not set. Please set it in your .env file.")

genai_client = genai.Client(api_key=GEMINI_API_KEY)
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


async def translate_lyrics(lyrics: str, retries: int = 3) -> str | None:
    prompt = (
        "Translate the following song lyrics into natural, fluent, and poetic Persian. "
        "Preserve the meaning, tone, and line breaks. "
        "Return ONLY the Persian translation without any introduction, notes, or extra text.\n\n"
        f"{lyrics}"
    )
    for attempt in range(1, retries + 1):
        try:
            response = await genai_client.aio.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
            )
            return response.text.strip() if response.text else None
        except Exception as e:
            print(f"Translation error (attempt {attempt}/{retries}): {e}")
            if "503" in str(e) and attempt < retries:
                await asyncio.sleep(2 * attempt)  # Wait 2s, then 4s
                continue
            return None
    return None


def build_block(label: str, text: str, max_len: int) -> str:
    safe_text = html.escape(text)
    if len(safe_text) > max_len:
        safe_text = safe_text[:max_len] + "..."
    return f"{label}\n<blockquote expandable>{safe_text}</blockquote>"


@dp.message(CommandStart())
async def handle_start(message: Message):
    first_name = html.escape(message.from_user.first_name or "friend")
    welcome_text = (
        f"🎧 <b>Hey {first_name}, welcome!</b>\n\n"
        "<i>Every great song has a story behind its words.</i>\n\n"
        "<blockquote>"
        "🎵 <b>In Private Chat:</b>\n"
        "Drop any audio file here and I'll reply with the full English lyrics + poetic Persian translation.\n\n"
        "📢 <b>In Your Channel:</b>\n"
        "Add me as an admin and I'll automatically pair every track you post with its lyrics."
        "</blockquote>\n\n"
        "✨ <i>Go ahead, send your first track!</i>"
    )
    await message.answer(welcome_text, parse_mode="HTML")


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

    translated = await translate_lyrics(lyrics)

    safe_performer = html.escape(performer)
    safe_title = html.escape(cleaned_title)
    header = f"🎵 <b>{safe_title}</b>\n👤 <i>{safe_performer}</i>\n\n"

    single_max = 4096 - len(header) - 80
    english_block = build_block("🇬🇧 <b>Lyrics:</b>", lyrics, single_max)

    if not translated:
        await message.reply(header + english_block, parse_mode="HTML")
        return

    persian_block = build_block("🇮🇷 <b>ترجمه فارسی:</b>", translated, single_max)
    combined_text = f"{header}{english_block}\n\n{persian_block}"

    if len(combined_text) <= 4096:
        await message.reply(combined_text, parse_mode="HTML")
    else:
        await message.reply(header + english_block, parse_mode="HTML")
        await message.reply(header + persian_block, parse_mode="HTML")


async def main():
    print("Bot is running...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
