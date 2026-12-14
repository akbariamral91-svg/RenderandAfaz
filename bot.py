import asyncio
import os
import re
import shutil
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

TOKEN = os.environ["BOT_TOKEN"]
BITRATE = os.environ.get("BITRATE", "128k")
MAX_FILE_BYTES = 49 * 1024 * 1024   # Telegram bot upload limit is 50 MB
MAX_TRACKS = 25                     # cap per request (playlists / albums)
DOWNLOAD_TIMEOUT = 900              # seconds

SPOTIFY_RE = re.compile(
    r"https://open\.spotify\.com/(?:intl-[a-z]+/)?(track|album|playlist)/[A-Za-z0-9]+"
)

# Only one download at a time (free server is small)
download_lock = asyncio.Semaphore(1)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام 👋\nلینک آهنگ، آلبوم یا پلی‌لیست اسپاتیفای رو بفرست تا MP3 بفرستم."
    )


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    match = SPOTIFY_RE.search(text)
    if not match:
        await update.message.reply_text("❌ لینک اسپاتیفای معتبر نیست.")
        return

    url = match.group(0)
    status = await update.message.reply_text("⏳ در حال دانلود... کمی صبر کن.")
    workdir = Path(tempfile.mkdtemp(prefix="spotbot_"))

    try:
        async with download_lock:
            proc = await asyncio.create_subprocess_exec(
                "spotdl", "download", url, "--bitrate", BITRATE,
                cwd=str(workdir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output, _ = await asyncio.wait_for(
                    proc.communicate(), timeout=DOWNLOAD_TIMEOUT
                )
            except asyncio.TimeoutError:
                proc.kill()
                await status.edit_text("❌ دانلود بیش از حد طول کشید.")
                return

        files = sorted(workdir.glob("*.mp3"))
        if not files:
            print(output.decode(errors="ignore")[-2000:])
            await status.edit_text("❌ دانلود ناموفق بود. بعداً دوباره امتحان کن.")
            return

        await status.edit_text(f"✅ دانلود شد. در حال ارسال {min(len(files), MAX_TRACKS)} فایل...")

        for f in files[:MAX_TRACKS]:
            if f.stat().st_size > MAX_FILE_BYTES:
                await update.message.reply_text(f"⚠️ {f.name} بزرگ‌تر از ۵۰ مگابایته و ارسال نشد.")
                continue
            with f.open("rb") as audio:
                await update.message.reply_audio(
                    audio=audio,
                    title=f.stem,
                    read_timeout=120,
                    write_timeout=120,
                )

        if len(files) > MAX_TRACKS:
            await update.message.reply_text(
                f"ℹ️ فقط {MAX_TRACKS} آهنگ اول ارسال شد."
            )
    except Exception as e:  # noqa: BLE001
        print("error:", e)
        await update.message.reply_text("❌ خطایی رخ داد.")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# --- tiny web server so Render's free Web Service sees an open port ---
class Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def serve():
    port = int(os.environ.get("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), Ping).serve_forever()


def main():
    threading.Thread(target=serve, daemon=True).start()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))
    app.run_polling()


if __name__ == "__main__":
    main()
