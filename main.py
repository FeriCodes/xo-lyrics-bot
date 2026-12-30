import re
import html
import asyncio
import aiohttp
from aiohttp import web
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, BotCommand
from aiogram.filters import CommandStart, Command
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


def split_text(text: str, limit: int = 3500) -> list[str]:
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut <= 0:
            cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        chunks.append(text)
    return chunks


def is_persian(text: str) -> bool:
    persian_chars = len(re.findall(r"[\u0600-\u06FF]", text))
    letters = len(re.findall(r"[A-Za-z\u0600-\u06FF]", text))
    return letters > 0 and (persian_chars / letters) > 0.3


async def fetch_lyrics(artist: str, title: str) -> str | None:
    url = "https://lrclib.net/api/get"
    params = {
        "artist_name": artist,
        "track_name": title,
    }
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params) as response:
                if response.status != 200:
                    return None
                data = await response.json()
                return data.get("plainLyrics")
    except Exception as e:
        print(f"Fetch error: {e}")
        return None


async def search_lyrics(query: str, limit: int = 8) -> list[dict]:
    url = "https://lrclib.net/api/search"
    params = {"q": query}
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params) as response:
                if response.status != 200:
                    return []
                results = await response.json()
    except Exception as e:
        print(f"Search error: {e}")
        return []

    # Keep only tracks with lyrics and skip duplicate artist+title pairs
    unique_tracks = []
    seen = set()
    for item in results:
        if not item.get("plainLyrics"):
            continue
        artist = item.get("artistName", "Unknown").strip()
        title = item.get("trackName", "Unknown").strip()
        key = (artist.lower(), title.lower())
        if key not in seen:
            seen.add(key)
            unique_tracks.append(item)
        if len(unique_tracks) >= limit:
            break

    return unique_tracks


async def fetch_lyrics_by_id(track_id: int) -> dict | None:
    url = f"https://lrclib.net/api/get/{track_id}"
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as response:
                if response.status != 200:
                    return None
                return await response.json()
    except Exception as e:
        print(f"Fetch by ID error: {e}")
        return None


async def translate_lyrics(lyrics: str, retries: int = 3) -> str | None:
    prompt = (
        "Create a line-by-line bilingual version of the following song lyrics. "
        "Write each original line first, followed immediately on the next line "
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
            if ("503" in str(e) or "429" in str(e)) and attempt < retries:
                await asyncio.sleep(2 * attempt)
                continue
            return None
    return None


async def send_lyrics_response(
    message: Message,
    performer: str,
    title: str,
    lyrics: str,
    reply: bool = True,
):
    translation_failed = False
    if is_persian(lyrics):
        content = lyrics
    else:
        bilingual = await translate_lyrics(lyrics)
        if bilingual:
            content = bilingual
        else:
            content = lyrics
            translation_failed = True

    safe_performer = html.escape(performer)
    safe_title = html.escape(title)

    if performer and performer.strip().lower() != "unknown" and performer.strip().lower() != title.strip().lower():
        header = f"🎵 <b>{safe_title}</b>\n👤 <i>{safe_performer}</i>\n\n"
    else:
        header = f"🎵 <b>{safe_title}</b>\n\n"

    if translation_failed:
        header += "⚠️ <i>Translation unavailable right now (showing original lyrics):</i>\n\n"

    chunks = split_text(content, limit=3500)
    total_parts = len(chunks)

    for index, chunk in enumerate(chunks, start=1):
        safe_chunk = html.escape(chunk)
        send_fn = message.reply if (reply and index == 1) else message.answer

        if total_parts == 1:
            full_text = f"{header}<blockquote expandable>{safe_chunk}</blockquote>"
        else:
            full_text = f"{header}<i>(Part {index}/{total_parts})</i>\n<blockquote expandable>{safe_chunk}</blockquote>"

        await send_fn(full_text, parse_mode="HTML")


@dp.message(CommandStart())
async def handle_start(message: Message):
    first_name = html.escape(message.from_user.first_name or "friend")
    welcome_text = (
        f"🎧 <b>Hey {first_name}, welcome!</b>\n\n"
        "<i>Every great song has a story behind its words.</i>\n\n"
        "<blockquote>"
        "🎵 <b>In Private Chat:</b>\n"
        "Send any audio file or simply type a song name to get line-by-line English lyrics and Persian translation.\n\n"
        "📢 <b>In Your Channel:</b>\n"
        "Add me as an admin and I'll automatically pair every track you post with its bilingual lyrics."
        "</blockquote>\n\n"
        "✨ <i>Go ahead, send a track or type a song name!</i>"
    )

    me = await message.bot.get_me()
    add_to_channel_url = f"https://t.me/{me.username}?startchannel=true&admin=post_messages"

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔎 Search a Song", callback_data="search_prompt")],
            [InlineKeyboardButton(text="📢 Add to My Channel", url=add_to_channel_url)],
            [InlineKeyboardButton(text="📖 How to Use", callback_data="show_help")],
        ]
    )

    await message.answer(welcome_text, reply_markup=keyboard, parse_mode="HTML")


@dp.message(Command("help"))
async def handle_help(message: Message):
    help_text = (
        "📖 <b>How to use this bot:</b>\n\n"
        "🎵 <b>1. Send an Audio File:</b>\n"
        "Forward or upload any song to get its lyrics & Persian translation.\n\n"
        "🔎 <b>2. Search by Name:</b>\n"
        "Just type a song title (e.g., <i>Imagine</i> or <i>Pink Floyd Wish You Were Here</i>) and pick from the list.\n\n"
        "📢 <b>3. Channel Automation:</b>\n"
        "Add me as an admin to your music channel (with permission to post messages) and I'll automatically reply to every track with its lyrics."
    )
    await message.answer(help_text, parse_mode="HTML")


@dp.callback_query(F.data == "show_help")
async def handle_help_callback(callback: CallbackQuery):
    await callback.answer()
    await handle_help(callback.message)


@dp.callback_query(F.data == "search_prompt")
async def handle_search_prompt(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer(
        "🔎 <b>Type the song name or artist</b> (e.g., <i>Imagine</i> or <i>Pink Floyd Wish You Were Here</i>):",
        parse_mode="HTML",
    )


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

        await send_lyrics_response(message, performer, cleaned_title, lyrics, reply=True)
    finally:
        if status_msg:
            try:
                await status_msg.delete()
            except Exception:
                pass


@dp.message(F.text, F.chat.type == "private")
async def handle_text_search(message: Message):
    query = message.text.strip()
    if not query or query.startswith("/") or len(query) > 100:
        return

    status_msg = await message.reply("🔍 <i>Searching...</i>", parse_mode="HTML")

    try:
        tracks = await search_lyrics(query)

        if not tracks:
            await message.reply(
                f"❌ No songs found for <b>{html.escape(query)}</b>.",
                parse_mode="HTML",
            )
            return

        # If only one clear match is found, send lyrics immediately
        if len(tracks) == 1:
            track = tracks[0]
            await send_lyrics_response(
                message,
                track.get("artistName", "Unknown"),
                track.get("trackName", "Unknown"),
                track["plainLyrics"],
                reply=True,
            )
            return

        # Build inline buttons for multiple matches
        buttons = []
        for track in tracks:
            artist = track.get("artistName", "Unknown").strip()
            title = track.get("trackName", "Unknown").strip()

            if artist.lower() != "unknown" and artist.lower() != title.lower():
                label = f"🎵 {title} — {artist}"
            else:
                label = f"🎵 {title}"

            if len(label) > 60:
                label = label[:57] + "..."
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=label,
                        callback_data=f"lyrics:{track['id']}",
                    )
                ]
            )

        keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.reply(
            f"🔎 Found <b>{len(tracks)}</b> matches for <i>{html.escape(query)}</i>.\nChoose a song:",
            reply_markup=keyboard,
            parse_mode="HTML",
        )
    finally:
        try:
            await status_msg.delete()
        except Exception:
            pass


@dp.callback_query(F.data.startswith("lyrics:"))
async def handle_lyrics_callback(callback: CallbackQuery):
    await callback.answer()
    track_id = int(callback.data.split(":")[1])

    await callback.message.edit_text("⏳ <i>Fetching lyrics & translating...</i>", parse_mode="HTML")

    try:
        track = await fetch_lyrics_by_id(track_id)
        if not track or not track.get("plainLyrics"):
            await callback.message.answer("❌ Sorry, lyrics for this track are no longer available.")
            return

        await send_lyrics_response(
            callback.message,
            track.get("artistName", "Unknown"),
            track.get("trackName", "Unknown"),
            track["plainLyrics"],
            reply=False,
        )
    finally:
        try:
            await callback.message.delete()
        except Exception:
            pass


@dp.message(F.chat.type == "private")
async def handle_unsupported(message: Message):
    await message.reply("🎧 Please send an audio file or type a song name!")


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
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Start the bot"),
            BotCommand(command="help", description="How to use the bot"),
        ]
    )
    print("Bot is running...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
