import re
import html
import asyncio
import aiohttp
from aiohttp import web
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
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, params=params) as response:
            if response.status != 200:
                return None
            data = await response.json()
            return data.get("plainLyrics")


async def translate_lyrics(lyrics: str, retries: int = 3) -> str | None:
    prompt = (
        "Create a line-by-line bilingual version of the following song lyrics. "
        "Write each original English line first, followed immediately on the next line "
        "by its natural, fluent, and conversational Persian translation. "
        "Preserve blank lines between stanzas. Leave simple vocalizations (like 'Ah', 'Oh', 'Yeah') as-is without translation. "
        "Return ONLY the bilingual lyrics without any introduction, notes, or extra text.\n\n"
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
                await asyncio.sleep(2 * attempt)
                continue
            return None
    return None


@dp.message(CommandStart())
async def handle_start(message: Message):
    first_name = html.escape(message.from_user.first_name or "friend")
    welcome_text = (
        f"🎧 <b>Hey {first_name}, welcome!</b>\n\n"
        "<i>Every great song has a story behind its words.</i>\n\n"
        "<blockquote>"
        "🎵 <b>In Private Chat:</b>\n"
        "Drop any audio file here and I'll reply with line-by-line English lyrics and Persian translation.\n\n"
        "📢 <b>In Your Channel:</b>\n"
        "Add me as an admin and I'll automatically pair every track you post with its bilingual lyrics."
        "</blockquote>\n\n"
        "✨ <i>Go ahead, send your first track!</i>"
    )
    await message.answer(welcome_text, parse_mode="HTML")


@dp.message(F.audio)
@dp.channel_post(F.audio)
async def handle_audio(message: Message):
    performer = message.audio.performer
    title = message.audio.title
    is_private = message.chat.type == "private"

    if not performer or not title:
        print("Missing metadata, skipping...")
        if is_private:
            await message.reply("❌ This audio file is missing artist or title metadata.")
        return

    status_msg = None
    if is_private:
        status_msg = await message.reply("⏳ <i>Finding lyrics & translating...</i>", parse_mode="HTML")

    try:
        cleaned_title = clean_title(title)
        lyrics = await fetch_lyrics(performer, cleaned_title)

        if not lyrics:
            print(f"Lyrics not found for: {performer} - {cleaned_title}")
            if is_private:
                await message.reply(
                    f"❌ Lyrics not found for <b>{html.escape(performer)} - {html.escape(cleaned_title)}</b>.",
                    parse_mode="HTML",
                )
            return

        bilingual = await translate_lyrics(lyrics)
        content = bilingual if bilingual else lyrics

        safe_performer = html.escape(performer)
        safe_title = html.escape(cleaned_title)
        header = f"🎵 <b>{safe_title}</b>\n👤 <i>{safe_performer}</i>\n\n"

        safe_content = html.escape(content)
        max_chunk = 4096 - len(header) - 50

        if len(safe_content) <= max_chunk:
            full_text = f"{header}<blockquote expandable>{safe_content}</blockquote>"
            await message.reply(full_text, parse_mode="HTML")
        else:
            # Split cleanly at a newline so no line gets cut in half
            split_idx = safe_content.rfind("\n", 0, max_chunk)
            if split_idx == -1:
                split_idx = max_chunk

            part1 = safe_content[:split_idx].strip()
            part2 = safe_content[split_idx:].strip()[:max_chunk]

            await message.reply(f"{header}<blockquote expandable>{part1}</blockquote>", parse_mode="HTML")
            await message.reply(
                f"{header}<i>(Part 2)</i>\n<blockquote expandable>{part2}</blockquote>", parse_mode="HTML"
            )
    finally:
        if status_msg:
            try:
                await status_msg.delete()
            except Exception:
                pass


async def health_check(request):
    return web.Response(text="Bot is alive!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Web server running on port {port}")


async def main():
    await start_web_server()
    print("Bot is running...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
