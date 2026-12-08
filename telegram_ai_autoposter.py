#!/usr/bin/env python3
"""ناشر آلي آمن لقناة كنز التطبيقات مع صورة سيبرانية مرفقة."""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

DB_PATH = Path(os.getenv("DB_PATH", "posted_content.sqlite3"))
TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL = os.getenv("TELEGRAM_CHANNEL", "@shakwkwh")
AI_KEY = os.environ["AI_API_KEY"]
AI_MODEL = os.environ["AI_MODEL"]
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "")
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
TZ = ZoneInfo(os.getenv("TZ", "Asia/Baghdad"))
POST_HOUR = int(os.getenv("POST_HOUR", "19"))
POST_MINUTE = int(os.getenv("POST_MINUTE", "0"))
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"
REQUIRE_IMAGE = os.getenv("REQUIRE_IMAGE", "1") == "1"

SYSTEM_PROMPT = r"""
أنت محرر آلي لقناة Telegram اسمها «كنز التطبيقات».
اكتب منشورًا عربيًا واحدًا يوميًا عن الأمن الرقمي الدفاعي، خصوصية الهاتف، حماية الحسابات، النسخ الاحتياطي، الصلاحيات، الاحتيال الإلكتروني، أو الإنتاجية التقنية.
الأسلوب: أبيض وأسود، يحاكي واجهة طرفية أو نظام سيبراني. استخدم كلمات مثل SYSTEM وSTATUS وSCAN و[OK] و[WARN]، من دون رموز تعبيرية.
ممنوع شرح اختراق الحسابات أو الأجهزة أو الشبكات، أو تجاوز كلمات المرور والمصادقة والحماية، أو برمجيات خبيثة، أو استهداف أنظمة لا يملكها المستخدم.
ممنوع الروابط المجهولة والتطبيقات المقرصنة. لا تخترع أسماء أو روابط أو أرقامًا أو تقييمات.
إذا احتاجت المعلومة تحققًا خارجيًا استخدم NEEDS_REVIEW، وإذا لم توجد فكرة آمنة استخدم NO_POST.
لا تذكر أنك ذكاء اصطناعي، ولا تكرر فكرة موجودة في سجل العناوين السابق.
أخرج JSON فقط بهذا الشكل:
{
  "status": "APPROVED أو NEEDS_REVIEW أو REJECTED أو NO_POST",
  "category": "privacy أو account_security أو mobile_security أو backup أو permissions أو scam_awareness أو productivity",
  "title": "عنوان من 5 إلى 12 كلمة",
  "telegram_text": "النص الكامل الجاهز للنشر بين 100 و180 كلمة",
  "external_links": [],
  "safety_reason": "سبب مختصر",
  "duplicate_key": "كلمة قصيرة تحدد فكرة المنشور"
}
النص المقبول يتضمن صندوق طرفية، فائدة عملية، ثلاث خطوات آمنة، تنبيهًا أمنيًا، سؤالًا تفاعليًا، ورابط القناة https://t.me/shakwkwh.
"""


def db_init() -> None:
    with sqlite3.connect(DB_PATH) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            duplicate_key TEXT NOT NULL,
            telegram_message_id INTEGER,
            created_at TEXT NOT NULL
        )""")
        con.commit()


def previous_titles(limit: int = 30) -> list[str]:
    with sqlite3.connect(DB_PATH) as con:
        rows = con.execute("SELECT title FROM posts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [row[0] for row in rows]


def extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("لم يرجع النموذج JSON صالحًا")
    return json.loads(text[start : end + 1])


def generate_post() -> dict:
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    prompt = f"أنشئ منشور اليوم بتاريخ {today}. العناوين السابقة: {json.dumps(previous_titles(), ensure_ascii=False)}. إذا تعذر التحقق استخدم NEEDS_REVIEW أو NO_POST."
    retryable_statuses = {429, 500, 502, 503, 504}
    response = None
    for attempt in range(5):
        response = requests.post(
            f"{AI_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {AI_KEY}", "Content-Type": "application/json"},
            json={"model": AI_MODEL, "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}], "temperature": 0.6, "max_tokens": 900},
            timeout=90,
        )
        if response.status_code not in retryable_statuses or attempt == 4:
            break
        retry_after = response.headers.get("Retry-After")
        try:
            delay = min(max(float(retry_after), 1.0), 60.0) if retry_after else 2 ** attempt
        except ValueError:
            delay = 2 ** attempt
        print(f"AI API returned {response.status_code}; retrying in {delay:.0f}s (attempt {attempt + 2}/5)")
        time.sleep(delay)
    if not response.ok:
        raise RuntimeError(f"AI API {response.status_code}: {response.text[:1000]}")
    response.raise_for_status()
    return extract_json(response.json()["choices"][0]["message"]["content"])


def validate_post(post: dict) -> tuple[bool, str]:
    required = {"status", "title", "telegram_text", "external_links", "duplicate_key"}
    if not required.issubset(post):
        return False, "حقول JSON ناقصة"
    if post["status"] != "APPROVED":
        return False, f"الحالة ليست APPROVED: {post['status']}"
    # sendPhoto يستخدم caption، لذلك نترك هامشًا تحت حد Telegram البالغ 1024 حرفًا.
    if not isinstance(post["telegram_text"], str) or not 80 <= len(post["telegram_text"]) <= 950:
        return False, "طول المنشور خارج الحد المسموح"
    if not isinstance(post["external_links"], list):
        return False, "external_links ليست قائمة"
    if any(link != "https://t.me/shakwkwh" for link in post["external_links"]):
        return False, "الرابط الخارجي يحتاج مراجعة"
    if "https://t.me/shakwkwh" not in post["telegram_text"]:
        return False, "رابط القناة غير موجود"
    with sqlite3.connect(DB_PATH) as con:
        exists = con.execute("SELECT 1 FROM posts WHERE duplicate_key = ? OR title = ? LIMIT 1", (post["duplicate_key"], post["title"])).fetchone()
    return (False, "المحتوى مكرر") if exists else (True, "OK")


def generate_cyber_image(post: dict) -> Path:
    """ينشئ صورة بلا نص؛ النص يُرسل كـ caption لتفادي أخطاء الكتابة داخل الصور."""
    if not IMAGE_MODEL:
        raise RuntimeError("IMAGE_MODEL غير معرّف")
    prompt = f"""Create a square black-and-white cyber-security illustration for a Telegram channel.
Topic: {post['title']}
Style: monochrome terminal interface, high contrast, black background, white line-art,
subtle grid, abstract shield or system console, clean modern composition.
Do not include readable words, letters, numbers, logos, UI buttons, or brand names.
No hacking scene, no hooded person, no weapons, no malware code. Defensive educational mood."""
    response = requests.post(
        f"{AI_BASE_URL}/images/generations",
        headers={"Authorization": f"Bearer {AI_KEY}", "Content-Type": "application/json"},
        json={"model": IMAGE_MODEL, "prompt": prompt, "size": "1024x1024", "n": 1},
        timeout=120,
    )
    response.raise_for_status()
    item = response.json()["data"][0]
    path = Path(tempfile.gettempdir()) / f"cyber_post_{int(time.time())}.png"
    if item.get("b64_json"):
        path.write_bytes(base64.b64decode(item["b64_json"]))
    elif item.get("url"):
        download = requests.get(item["url"], timeout=60)
        download.raise_for_status()
        path.write_bytes(download.content)
    else:
        raise RuntimeError("واجهة الصور لم تُرجع رابطًا أو بيانات صورة")
    return path


def telegram_send_message(text: str) -> int:
    response = requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", json={"chat_id": CHANNEL, "text": text, "disable_web_page_preview": True}, timeout=30)
    if not response.ok:
        raise RuntimeError(f"Telegram sendMessage {response.status_code}: {response.text[:1000]}")
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body)
    return int(body["result"]["message_id"])


def telegram_send_photo(image_path: Path, caption: str) -> int:
    with image_path.open("rb") as image_file:
        response = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto",
            data={"chat_id": CHANNEL, "caption": caption},
            files={"photo": (image_path.name, image_file, "image/png")},
            timeout=30,
        )
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(body)
    return int(body["result"]["message_id"])


def save_post(post: dict, message_id: int | None) -> None:
    with sqlite3.connect(DB_PATH) as con:
        con.execute("INSERT INTO posts(title, duplicate_key, telegram_message_id, created_at) VALUES (?, ?, ?, ?)", (post["title"], post["duplicate_key"], message_id, datetime.now(TZ).isoformat()))
        con.commit()


def run_once() -> None:
    db_init()
    post = generate_post()
    valid, reason = validate_post(post)
    if not valid:
        print(json.dumps({"published": False, "reason": reason, "post": post}, ensure_ascii=False, indent=2))
        return
    if DRY_RUN:
        print(json.dumps({"published": False, "dry_run": True, "post": post}, ensure_ascii=False, indent=2))
        return
    image_path = None
    try:
        image_path = generate_cyber_image(post)
        message_id = telegram_send_photo(image_path, post["telegram_text"])
    except Exception:
        if REQUIRE_IMAGE:
            raise
        message_id = telegram_send_message(post["telegram_text"])
    finally:
        if image_path:
            image_path.unlink(missing_ok=True)
    save_post(post, message_id)
    print(json.dumps({"published": True, "message_id": message_id, "title": post["title"]}, ensure_ascii=False))


def seconds_until_next_post() -> float:
    from datetime import timedelta
    now = datetime.now(TZ)
    target = now.replace(hour=POST_HOUR, minute=POST_MINUTE, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        run_once()
        return
    db_init()
    print(f"Autoposter active; next post at {POST_HOUR:02d}:{POST_MINUTE:02d} {os.getenv('TZ', 'Asia/Baghdad')}")
    while True:
        time.sleep(max(seconds_until_next_post(), 1))
        try:
            run_once()
        except Exception as exc:
            print(f"AUTOMATION_ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        time.sleep(2)


if __name__ == "__main__":
    main()
