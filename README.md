# TikTok Downloader + MP3 Converter Bot

## Setup
1. In Telegram, open @BotFather, send /newbot and copy the token.
2. Rename `.env.example` to `.env` and paste the token.
3. Install Python 3.10+ and FFmpeg (Windows: `winget install ffmpeg`; Ubuntu: `sudo apt install ffmpeg`).
4. Run:

       pip install -r requirements.txt
       python bot.py

## Run 24/7 with Docker (VPS)
    docker build -t tiktok-bot .
    docker run -d --restart unless-stopped --env-file .env tiktok-bot

## Notes
- Telegram limits: the bot can receive 20 MB and send 50 MB. To raise this to 2000 MB,
  run a local Bot API server on the same machine and set `LOCAL_API_URL` in `.env`.
- If TikTok downloads stop working: `pip install -U "yt-dlp[default,curl-cffi]"`.
- Photo slideshows are not supported as video.
- Needs an always-on host (not Netlify). Download only content you have the right to use.
