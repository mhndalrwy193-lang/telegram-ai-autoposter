#!/usr/bin/env python3
"""إرسال تقرير أسبوعي مختصر إلى حساب المشرف عبر Telegram."""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

DB_PATH = os.getenv("DB_PATH", "posted_content.sqlite3")
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ADMIN_CHAT_ID = os.environ["ADMIN_CHAT_ID"]
TZ = ZoneInfo(os.getenv("TZ", "Asia/Baghdad"))


def main() -> None:
    now = datetime.now(TZ)
    since = (now - timedelta(days=7)).isoformat()
    with sqlite3.connect(DB_PATH) as con:
        rows = con.execute(
            "SELECT title, created_at FROM posts WHERE created_at >= ? ORDER BY created_at DESC",
            (since,),
        ).fetchall()
    lines = [
        "[SYSTEM] WEEKLY REPORT",
        f"[PERIOD] {since[:10]} -> {now.date().isoformat()}",
        f"[POSTS] {len(rows)}",
        "",
        "[TITLES]",
    ]
    lines.extend(f"- {title}" for title, _ in rows[:20])
    lines.extend(["", "[STATUS] [OK] سجل النشر يعمل عبر GitHub Actions."])
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={"chat_id": ADMIN_CHAT_ID, "text": "\n".join(lines)},
        timeout=30,
    )
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError(response.json())


if __name__ == "__main__":
    main()
