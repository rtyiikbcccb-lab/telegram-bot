import os

from fastapi import FastAPI, Header, Request, status
from fastapi.responses import JSONResponse
from telegram import Update
from telegram.ext import Application

from bot import build_application


app = FastAPI()
telegram_application: Application | None = None
initialized = False


async def initialize_application() -> Application:
    global initialized, telegram_application
    if telegram_application is None:
        telegram_application = build_application()
    if not initialized:
        await telegram_application.initialize()
        initialized = True
    return telegram_application


@app.get("/")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> JSONResponse:
    expected_secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if not expected_secret:
        return JSONResponse(
            {"ok": False, "error": "Webhook secret is not configured"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    if x_telegram_bot_api_secret_token != expected_secret:
        return JSONResponse(
            {"ok": False, "error": "Unauthorized"},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if not os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        return JSONResponse(
            {"ok": False, "error": "Telegram bot token is not configured"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    bot_application = await initialize_application()
    update = Update.de_json(await request.json(), bot_application.bot)
    await bot_application.process_update(update)
    return JSONResponse({"ok": True})
