#!/usr/bin/env python3
"""عامل أوامر Telegram خفيف يعمل عبر GitHub Actions المجدولة."""

from __future__ import annotations

import json
import os
from pathlib import Path

import requests

from telegram_ai_autoposter import run_once

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
AUTHORIZED_CHAT_ID = str(os.getenv("TELEGRAM_ADMIN_CHAT_ID") or os.environ["ADMIN_CHAT_ID"])
OFFSET_PATH = Path(os.getenv("TELEGRAM_UPDATE_OFFSET_PATH", "telegram_update_offset.txt"))
API = f"https://api.telegram.org/bot{TOKEN}"


def telegram_call(method: str, **payload):
    response = requests.post(f"{API}/{method}", json=payload, timeout=60)
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body)
    return body["result"]


def send_message(chat_id: str, text: str) -> None:
    telegram_call("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview=True)


def read_offset() -> int:
    try:
        return int(OFFSET_PATH.read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        return 0


def write_offset(offset: int) -> None:
    OFFSET_PATH.write_text(f"{offset}\n", encoding="utf-8")


def handle_update(update: dict) -> None:
    message = update.get("message") or update.get("channel_post") or {}
    chat = message.get("chat") or {}
    chat_id = str(chat.get("id", ""))
    if chat_id != AUTHORIZED_CHAT_ID:
        return

    text = (message.get("text") or "").strip().split()[0] if message.get("text") else ""
    if text in {"/start", "/help"}:
        send_message(chat_id, "الأوامر المتاحة:\n/post - إنشاء ونشر منشور جديد\n/status - التحقق من جاهزية البوت\n/help - عرض هذه المساعدة")
    elif text == "/status":
        send_message(chat_id, "[STATUS] [OK] البوت جاهز لاستقبال الأوامر.")
    elif text == "/post":
        send_message(chat_id, "[SYSTEM] جارٍ إنشاء المنشور والتحقق منه ثم نشره...")
        try:
            run_once()
            send_message(chat_id, "[STATUS] [OK] اكتمل إنشاء المنشور ومحاولة نشره في القناة.")
        except Exception as exc:
            send_message(chat_id, f"[STATUS] [ERROR] تعذر النشر: {type(exc).__name__}")


def main() -> None:
    offset = read_offset()
    updates = telegram_call("getUpdates", offset=offset, timeout=5, allowed_updates=["message"])
    highest = offset
    for update in updates:
        highest = max(highest, int(update["update_id"]) + 1)
        try:
            handle_update(update)
        except Exception as exc:
            # لا نوقف بقية التحديثات بسبب أمر واحد معطوب.
            print(json.dumps({"update_error": type(exc).__name__}, ensure_ascii=False))
    if highest != offset:
        write_offset(highest)
    print(json.dumps({"processed_updates": len(updates), "next_offset": highest}))


if __name__ == "__main__":
    main()
