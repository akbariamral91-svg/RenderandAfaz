import os, re, glob, asyncio, tempfile, threading, logging
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
import yt_dlp
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, filters, ContextTypes

logging.basicConfig(level=logging.INFO)
TOKEN = os.environ["BOT_TOKEN"]
SECRET_COOKIES = "/etc/secrets/cookies.txt"
COOKIES = "/tmp/cookies.txt"


def build_cookies():
    """فایل کوکی را اصلاح می‌کند: حذف #HttpOnly_ و تبدیل فاصله‌ها به Tab."""
    if not os.path.exists(SECRET_COOKIES):
        print("COOKIES: secret file not found")
        return
    out = ["# Netscape HTTP Cookie File"]
    with open(SECRET_COOKIES, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip().replace("\r", "")
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            if not line or line.startswith("#"):
                continue
            parts = re.split(r"\s+", line, maxsplit=6)
            if len(parts) == 7:
                out.append("\t".join(parts))
    with open(COOKIES, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    print("COOKIES: valid lines =", len(out) - 1)


build_cookies()

SPOTIFY_RE = re.compile(r"https?://open\.spotify\.com/(?:intl-[a-z]+/)?track/[A-Za-z0-9]+")


def spotify_info(url: str) -> str:
    url = url.split("?")[0]
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}, timeout=15)
    html = r.text
    title = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    desc = re.search(r'<meta property="og:description" content="([^"]+)"', html)
    if not title:
        raise ValueError("اطلاعات آهنگ پیدا نشد")
    artist = desc.group(1).split(" · ")[0] if desc else ""
    return f"{artist} - {title.group(1)}".strip(" -")


def download(query: str, outdir: str) -> str:
    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(outdir, "%(title).80s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "retries": 5,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
    }
    if os.path.exists(COOKIES):
        opts["cookiefile"] = COOKIES
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([f"ytsearch1:{query} audio"])
    files = glob.glob(os.path.join(outdir, "*.mp3"))
    if not files:
        raise RuntimeError("فایلی ساخته نشد")
    return files[0]


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("لینک آهنگ اسپاتیفای رو بفرست 🎵")


async def handle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    m = SPOTIFY_RE.search(update.message.text or "")
    if not m:
        await update.message.reply_text("لینک معتبر آهنگ اسپاتیفای بفرست.")
        return
    msg = await update.message.reply_text("⏳ در حال پردازش...")
    loop = asyncio.get_running_loop()
    try:
        query = await loop.run_in_executor(None, spotify_info, m.group(0))
        with tempfile.TemporaryDirectory() as tmp:
            path = await loop.run_in_executor(None, download, query, tmp)
            with open(path, "rb") as f:
                await update.message.reply_audio(f, title=query, read_timeout=120, write_timeout=120)
        await msg.delete()
    except Exception as e:
        logging.exception("fail")
        await msg.edit_text(f"❌ خطا: {str(e)[:300]}")


def health_server():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass
    HTTPServer(("0.0.0.0", int(os.environ.get("PORT", 10000))), H).serve_forever()


if __name__ == "__main__":
    threading.Thread(target=health_server, daemon=True).start()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle))
    app.run_polling()
