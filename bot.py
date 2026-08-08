import os
import json
import time
import sqlite3
import threading
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer


# =========================
# تنظیمات
# =========================

BOT_TOKEN = os.environ.get("BOT_TOKEN")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is not set")

DB_PATH = os.environ.get("DB_PATH", "alpha.db")

API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"


# =========================
# دیتابیس
# =========================

db_lock = threading.Lock()


def get_db():
    connection = sqlite3.connect(DB_PATH, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with db_lock:
        connection = get_db()

        connection.execute("""
            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS study_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                minutes INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            )
        """)

        connection.commit()
        connection.close()


# =========================
# وضعیت کاربران
# =========================

user_states = {}
active_timers = {}


# =========================
# Telegram API
# =========================

def telegram(method, data=None):
    url = f"{API_URL}/{method}"

    if data is None:
        data = {}

    encoded = urllib.parse.urlencode(data).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=encoded,
        headers={
            "Content-Type": "application/x-www-form-urlencoded"
        }
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = response.read().decode("utf-8")
            return json.loads(result)

    except Exception as error:
        print("Telegram API error:", error)
        return None


def send_message(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text
    }

    if keyboard:
        data["reply_markup"] = json.dumps(
            keyboard,
            ensure_ascii=False
        )

    return telegram("sendMessage", data)


# =========================
# منوی اصلی
# =========================

MAIN_KEYBOARD = {
    "keyboard": [
        [
            {"text": "📚 درس‌های من"},
            {"text": "➕ افزودن درس"}
        ],
        [
            {"text": "⏱ شروع مطالعه"},
            {"text": "📊 آمار مطالعه"}
        ],
        [
            {"text": "❓ راهنما"}
        ]
    ],
    "resize_keyboard": True
}


def show_main_menu(chat_id):
    send_message(
        chat_id,
        "🤖 ALPHA\n\n"
        "سلام! من دستیار مطالعه‌ات هستم.\n"
        "یکی از گزینه‌های زیر را انتخاب کن:",
        MAIN_KEYBOARD
    )


# =========================
# درس‌ها
# =========================

def get_subjects(user_id):
    with db_lock:
        connection = get_db()

        rows = connection.execute(
            """
            SELECT name
            FROM subjects
            WHERE user_id = ?
            ORDER BY id ASC
            """,
            (user_id,)
        ).fetchall()

        connection.close()

    return [row["name"] for row in rows]


def add_subject(user_id, name):
    with db_lock:
        connection = get_db()

        connection.execute(
            """
            INSERT INTO subjects (user_id, name, created_at)
            VALUES (?, ?, ?)
            """,
            (user_id, name, int(time.time()))
        )

        connection.commit()
        connection.close()


def show_subjects(chat_id, user_id):
    subjects = get_subjects(user_id)

    if not subjects:
        send_message(
            chat_id,
            "📚 هنوز هیچ درسی اضافه نکردی.\n\n"
            "روی «➕ افزودن درس» بزن و اولین درس را اضافه کن.",
            MAIN_KEYBOARD
        )
        return

    text = "📚 درس‌های تو:\n\n"

    for index, subject in enumerate(subjects, 1):
        text += f"{index}. {subject}\n"

    text += "\nبرای شروع مطالعه، روی «⏱ شروع مطالعه» بزن."

    send_message(
        chat_id,
        text,
        MAIN_KEYBOARD
    )


# =========================
# آمار
# =========================

def get_statistics(user_id):
    with db_lock:
        connection = get_db()

        row = connection.execute(
            """
            SELECT
                COUNT(*) AS sessions,
                COALESCE(SUM(minutes), 0) AS total_minutes
            FROM study_sessions
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

        connection.close()

    return row["sessions"], row["total_minutes"]


def show_statistics(chat_id, user_id):
    sessions, total_minutes = get_statistics(user_id)

    hours = total_minutes // 60
    minutes = total_minutes % 60

    send_message(
        chat_id,
        "📊 آمار مطالعه\n\n"
        f"🔹 تعداد جلسات: {sessions}\n"
        f"🔹 مجموع مطالعه: {hours} ساعت و {minutes} دقیقه\n\n"
        "ادامه بده! 💪📚",
        MAIN_KEYBOARD
    )


# =========================
# تایمر مطالعه
# =========================

def finish_timer(user_id, chat_id, subject, minutes):
    time.sleep(minutes * 60)

    active_timers.pop(user_id, None)

    with db_lock:
        connection = get_db()

        connection.execute(
            """
            INSERT INTO study_sessions
            (user_id, subject, minutes, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                user_id,
                subject,
                minutes,
                int(time.time())
            )
        )

        connection.commit()
        connection.close()

    send_message(
        chat_id,
        "🎉 آفرین!\n\n"
        f"جلسه‌ی مطالعه‌ی «{subject}» تمام شد.\n"
        f"⏱ مدت مطالعه: {minutes} دقیقه\n\n"
        "استراحت کوتاه کن و دوباره ادامه بده. 💪",
        MAIN_KEYBOARD
    )


def start_timer(chat_id, user_id, subject, minutes):
    if user_id in active_timers:
        send_message(
            chat_id,
            "⚠️ یک تایمر در حال اجرا داری.\n"
            "اول همان جلسه را تمام کن."
        )
        return

    active_timers[user_id] = {
        "subject": subject,
        "minutes": minutes,
        "started_at": time.time()
    }

    thread = threading.Thread(
        target=finish_timer,
        args=(user_id, chat_id, subject, minutes),
        daemon=True
    )

    thread.start()

    send_message(
        chat_id,
        "🚀 مطالعه شروع شد!\n\n"
        f"📚 درس: {subject}\n"
        f"⏱ زمان: {minutes} دقیقه\n\n"
        "گوشی رو بذار کنار و شروع کن. 🔥",
        MAIN_KEYBOARD
    )


# =========================
# پردازش پیام
# =========================

def handle_message(message):
    if "chat" not in message:
        return

    chat_id = message["chat"]["id"]
    user_id = message["from"]["id"]

    text = message.get("text", "").strip()

    if not text:
        return

    # -------------------------
    # دستورات
    # -------------------------

    if text == "/start":
        user_states.pop(user_id, None)

        show_main_menu(chat_id)
        return

    if text == "/help":
        send_message(
            chat_id,
            "❓ راهنمای ALPHA\n\n"
            "📚 درس‌های من → نمایش درس‌ها\n"
            "➕ افزودن درس → اضافه کردن درس جدید\n"
            "⏱ شروع مطالعه → شروع تایمر\n"
            "📊 آمار مطالعه → مشاهده مجموع مطالعه\n\n"
            "برای شروع فقط از منوی پایین استفاده کن.",
            MAIN_KEYBOARD
        )
        return

    # -------------------------
    # افزودن درس
    # -------------------------

    if text == "➕ افزودن درس":
        user_states[user_id] = "adding_subject"

        send_message(
            chat_id,
            "✏️ اسم درس را بفرست.\n\n"
            "مثلاً:\n"
            "زیست\n"
            "شیمی\n"
            "فیزیک"
        )
        return

    if user_states.get(user_id) == "adding_subject":
        if len(text) > 100:
            send_message(
                chat_id,
                "❌ اسم درس خیلی طولانی است."
            )
            return

        add_subject(user_id, text)

        user_states.pop(user_id, None)

        send_message(
            chat_id,
            f"✅ درس «{text}» اضافه شد.",
            MAIN_KEYBOARD
        )
        return

    # -------------------------
    # نمایش درس‌ها
    # -------------------------

    if text == "📚 درس‌های من":
        show_subjects(chat_id, user_id)
        return

    # -------------------------
    # شروع مطالعه
    # -------------------------

    if text == "⏱ شروع مطالعه":
        subjects = get_subjects(user_id)

        if not subjects:
            send_message(
                chat_id,
                "❌ هنوز درسی نداری.\n\n"
                "اول یک درس اضافه کن.",
                MAIN_KEYBOARD
            )
            return

        user_states[user_id] = "choosing_subject"

        subject_text = "📚 یکی از درس‌ها را انتخاب کن:\n\n"

        for index, subject in enumerate(subjects, 1):
            subject_text += f"{index}. {subject}\n"

        subject_text += "\nاسم درس را دقیقاً بفرست."

        send_message(
            chat_id,
            subject_text
        )
        return

    # -------------------------
    # انتخاب درس
    # -------------------------

    if user_states.get(user_id) == "choosing_subject":
        subjects = get_subjects(user_id)

        if text not in subjects:
            send_message(
                chat_id,
                "❌ این درس در لیستت نیست.\n\n"
                "اسم یکی از درس‌های موجود را دقیقاً بفرست."
            )
            return

        user_states[user_id] = {
            "state": "choosing_minutes",
            "subject": text
        }

        send_message(
            chat_id,
            f"📚 درس انتخاب شد: {text}\n\n"
            "⏱ چند
