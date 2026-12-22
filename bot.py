import asyncio, logging, os, re, tempfile, uuid
from pathlib import Path

import yt_dlp
from dotenv import load_dotenv
from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keeps the token out of logs
log = logging.getLogger("bot")

TOKEN = os.getenv("BOT_TOKEN")
API_URL = os.getenv("LOCAL_API_URL", "").rstrip("/")  # optional, for big files
MAX_IN = (2000 if API_URL else 20) * 1024 * 1024
MAX_OUT = (2000 if API_URL else 50) * 1024 * 1024
TIKTOK = re.compile(r"https?://(?:[\w-]+\.)?tiktok\.com/[^\s]+", re.I)
JOBS = asyncio.Semaphore(3)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Send me:\n"
        "• a TikTok link → video (best quality) or MP3\n"
        "• a video file → MP3\n\n"
        f"Max upload to me: {MAX_IN // 1024 // 1024} MB")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    match = TIKTOK.search(update.message.text)
    if not match:
        await update.message.reply_text("Send a TikTok link or a video file.")
        return
    key = uuid.uuid4().hex[:10]
    context.user_data[key] = match.group(0)
    await update.message.reply_text("Choose a format:", reply_markup=InlineKeyboardMarkup(
        [[Button("🎬 Video", callback_data=f"v:{key}"),
          Button("🎵 MP3", callback_data=f"a:{key}")]]))


def download(url: str, folder: str, audio: bool):
    opts = {
        "outtmpl": f"{folder}/%(id)s.%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "socket_timeout": 30,
    }
    if audio:
        opts["format"] = "ba/b"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                   "preferredcodec": "mp3",
                                   "preferredquality": "320"}]
    else:
        opts["format"] = "bv*+ba/b"
        # highest resolution first, H.264 on ties so it plays everywhere
        opts["format_sort"] = ["res", "vcodec:h264"]
        opts["merge_output_format"] = "mp4"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    files = [p for p in Path(folder).iterdir() if p.suffix != ".part"]
    if not files:
        raise RuntimeError("Nothing was downloaded")
    return max(files, key=lambda p: p.stat().st_size), info.get("title") or "TikTok"


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    kind, key = query.data.split(":")
    url = context.user_data.pop(key, None)
    if not url:
        await query.edit_message_text("Link expired. Please send it again.")
        return
    await query.edit_message_text("⏳ Downloading...")
    message = query.message
    try:
        async with JOBS:
            with tempfile.TemporaryDirectory() as tmp:
                path, title = await asyncio.to_thread(download, url, tmp, kind == "a")
                if path.stat().st_size > MAX_OUT:
                    await query.edit_message_text("❌ File is too large for Telegram.")
                    return
                if kind == "a":
                    await message.reply_audio(path, title=title[:64], write_timeout=300)
                else:
                    # sent as a document so Telegram does not recompress it
                    await message.reply_document(path, caption=title[:1000],
                                                 write_timeout=300)
        await query.delete_message()
    except Exception:
        log.exception("Download failed")
        await query.edit_message_text(
            "❌ Failed. The video may be private, removed, a photo slideshow, or blocked.")


async def to_mp3(source: Path, target: Path):
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(source),
        "-vn", "-codec:a", "libmp3lame", "-q:a", "0", str(target),
        stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=600)
    except asyncio.TimeoutError:
        proc.kill()
        raise
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace"))


async def on_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    media = message.video or message.video_note or message.animation or message.document
    if media.file_size and media.file_size > MAX_IN:
        await message.reply_text(f"❌ Too large. Max is {MAX_IN // 1024 // 1024} MB.")
        return
    status = await message.reply_text("⏳ Converting...")
    name = Path(getattr(media, "file_name", None) or "audio").stem[:60]
    try:
        async with JOBS:
            with tempfile.TemporaryDirectory() as tmp:
                source, target = Path(tmp, "input"), Path(tmp, f"{name}.mp3")
                tg_file = await media.get_file(read_timeout=300)
                await tg_file.download_to_drive(source, read_timeout=300)
                await to_mp3(source, target)
                if target.stat().st_size > MAX_OUT:
                    await status.edit_text("❌ MP3 is too large to send.")
                    return
                await message.reply_audio(target, title=name, write_timeout=300)
        await status.delete()
    except Exception:
        log.exception("Conversion failed")
        await status.edit_text("❌ Conversion failed. Does the video have sound?")


def main():
    if not TOKEN:
        raise SystemExit("Set BOT_TOKEN in the .env file")
    builder = Application.builder().token(TOKEN).concurrent_updates(True)
    if API_URL:
        builder = (builder.base_url(f"{API_URL}/bot")
                   .base_file_url(f"{API_URL}/file/bot").local_mode(True))
    app = builder.build()
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CallbackQueryHandler(on_button, pattern=r"^[va]:"))
    app.add_handler(MessageHandler(
        filters.VIDEO | filters.VIDEO_NOTE | filters.ANIMATION | filters.Document.VIDEO,
        on_video))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
