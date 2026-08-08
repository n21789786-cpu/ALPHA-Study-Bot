import os
import json
import time
import sqlite3
import urllib.request
import urllib.parse
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

TOKEN = os.environ.get("BOT_TOKEN")
DB = os.environ.get("DB_PATH", "alpha.db")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is not set")

API = f"https://api.telegram.org/bot{TOKEN}/"

DEFAULT_SUBJECTS = ["زیست", "شیمی", "فیزیک", "ریاضی"]
state = {}


def api(method, data=None):
    if data:
        body = urllib.parse.urlencode(data).encode()
        request = urllib.request.Request(API + method, data=body)
    else:
        request = urllib.request.Request(API + method)

    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode())


def database():
    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row
    return connection


def init_database():
    connection = database()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            goal INTEGER DEFAULT 180
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS subjects (
            user_id INTEGER,
            name TEXT,
            UNIQUE(user_id, name)
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            subject TEXT,
            seconds INTEGER,
            created TEXT
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS timers (
            user_id INTEGER PRIMARY KEY,
            subject TEXT,
            started TEXT
        )
    """)

    connection.commit()
    connection.close()


def ensure_user(user_id):
    connection = database()

    connection.execute(
        "INSERT OR IGNORE INTO users(user_id, goal) VALUES(?, ?)",
        (user_id, 180)
    )

    for subject in DEFAULT_SUBJECTS:
        connection.execute(
            "INSERT OR IGNORE INTO subjects(user_id, name) VALUES(?, ?)",
            (user_id, subject)
        )

    connection.commit()
    connection.close()


def menu():
    return [
        ["شروع مطالعه", "توقف"],
        ["پایان مطالعه", "آمار"],
        ["درس‌ها", "هدف روزانه"],
        ["رکورد", "افزودن درس"],
        ["راهنما"]
    ]


def send_message(chat_id, text):
    api("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "reply_markup": json.dumps({
            "keyboard": menu(),
            "resize_keyboard": True
        })
    })


def current_time():
    return datetime.now(timezone.utc)


def format_time(seconds):
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def total_time(user_id, start=None):
    connection = database()

    if start:
        result = connection.execute(
            """
            SELECT COALESCE(SUM(seconds), 0) AS total
            FROM sessions
            WHERE user_id=? AND created>=?
            """,
            (user_id, start.isoformat())
        ).fetchone()
    else:
        result = connection.execute(
            """
            SELECT COALESCE(SUM(seconds), 0) AS total
            FROM sessions
            WHERE user_id=?
            """,
            (user_id,)
        ).fetchone()

    connection.close()

    return int(result["total"])


def handle_message(message):
    user_id = message["chat"]["id"]
    text = message.get("text", "").strip()

    ensure_user(user_id)

    if text == "/start":
        send_message(
            user_id,
            "ALPHA\n\n"
            "سیستم مطالعه شخصی شما\n\n"
            "یک گزینه را انتخاب کنید."
        )
        return

    if text == "شروع مطالعه":
        connection = database()

        active = connection.execute(
            "SELECT subject FROM timers WHERE user_id=?",
            (user_id,)
        ).fetchone()

        if active:
            connection.close()

            send_message(
                user_id,
                f"تایمر فعال است.\nدرس: {active['subject']}"
            )
            return

        subjects = connection.execute(
            "SELECT name FROM subjects WHERE user_id=? ORDER BY rowid",
            (user_id,)
        ).fetchall()

        connection.close()
        
        state[user_id] = "choose_subject"
