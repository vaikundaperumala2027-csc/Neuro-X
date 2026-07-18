"""
NEURO-X — Offline Cybersecurity-Themed AI Assistant
=====================================================
Application factory + blueprints. No external AI API calls anywhere —
the chatbot is rule-based (models/chatbot.py), voice runs client-side via
the Web Speech API, and the "file scanner" computes real cryptographic
hashes locally. Everything works with the Wi-Fi off.
"""

import hashlib
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

from flask import Flask, Blueprint, g, jsonify, render_template, request, current_app
from werkzeug.utils import secure_filename

from models import calculator, chatbot, reminder, speech

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
NOTES_DIR = os.path.join(BASE_DIR, "notes")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB — this is a hash scanner, not a file host

APP_START_TIME = time.time()

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    due_date    TEXT,
    priority    TEXT DEFAULT 'normal',
    done        INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sender      TEXT NOT NULL,
    message     TEXT NOT NULL,
    intent      TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS file_scans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL,
    md5         TEXT NOT NULL,
    sha1        TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    uploaded_at TEXT NOT NULL
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Notes (stored as plain files inside notes/, per the project layout)
# --------------------------------------------------------------------------

_SLUG_RE = re.compile(r"[^a-z0-9\-]+")


def _slugify(text: str, fallback: str = "note") -> str:
    text = (text or "").strip().lower()[:40]
    text = text.replace(" ", "-")
    text = _SLUG_RE.sub("", text)
    return text or fallback


def create_note(content: str) -> str:
    content = (content or "").strip()
    if not content:
        raise ValueError("Note content can't be empty.")
    first_line = content.splitlines()[0][:40]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"{stamp}_{_slugify(first_line)}.md"
    path = os.path.join(NOTES_DIR, filename)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return filename


def list_notes():
    if not os.path.isdir(NOTES_DIR):
        return []
    entries = []
    for filename in os.listdir(NOTES_DIR):
        if filename.startswith("."):
            continue
        path = os.path.join(NOTES_DIR, filename)
        if not os.path.isfile(path):
            continue
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
        title = content.splitlines()[0] if content else filename
        entries.append({
            "filename": filename,
            "title": title[:80],
            "snippet": content[:160],
            "modified": os.path.getmtime(path),
        })
    entries.sort(key=lambda e: e["modified"], reverse=True)
    return entries


def read_note(filename: str) -> str:
    safe_name = secure_filename(filename)
    path = os.path.join(NOTES_DIR, safe_name)
    if not os.path.isfile(path):
        raise FileNotFoundError("Note not found.")
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def delete_note(filename: str) -> bool:
    safe_name = secure_filename(filename)
    path = os.path.join(NOTES_DIR, safe_name)
    if os.path.isfile(path):
        os.remove(path)
        return True
    return False


# --------------------------------------------------------------------------
# Blueprints
# --------------------------------------------------------------------------

main_bp = Blueprint("main", __name__)
api_bp = Blueprint("api", __name__, url_prefix="/api")


@main_bp.route("/")
def index():
    return render_template("index.html")


@main_bp.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")


@main_bp.route("/chatbot")
def chatbot_page():
    return render_template("chatbot.html")


# ---- Chat -----------------------------------------------------------------

@api_bp.route("/chat", methods=["POST"])
def api_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Empty message."}), 400

    db = get_db()
    db.execute(
        "INSERT INTO chat_history (sender, message, intent, created_at) VALUES (?, ?, ?, ?)",
        ("user", message, None, datetime.now(timezone.utc).isoformat()),
    )
    db.commit()

    parsed = speech.parse_intent(message)
    intent = parsed["intent"]
    payload = parsed["payload"]

    if intent == "calculate":
        try:
            result = calculator.calculate(payload["expression"])
            reply = f"Result: {payload['expression'].strip()} = {result}"
        except calculator.CalculatorError as exc:
            reply = f"Calculation error: {exc}"

    elif intent == "reminder":
        try:
            reminder.add_reminder(db, payload["title"], payload.get("due_date", ""))
            due_txt = f" (due {payload['due_date']})" if payload.get("due_date") else ""
            reply = f"Reminder logged: \"{payload['title']}\"{due_txt}. Check the dashboard to manage it."
        except ValueError as exc:
            reply = f"Couldn't set that reminder: {exc}"

    elif intent == "note":
        try:
            filename = create_note(payload["content"])
            reply = f"Note saved to notes/{filename}."
        except ValueError as exc:
            reply = f"Couldn't save that note: {exc}"

    else:
        reply = chatbot.get_response(payload.get("message", message))

    db.execute(
        "INSERT INTO chat_history (sender, message, intent, created_at) VALUES (?, ?, ?, ?)",
        ("neuro-x", reply, intent, datetime.now(timezone.utc).isoformat()),
    )
    db.commit()

    return jsonify({
        "reply": reply,
        "speech_text": speech.clean_for_speech(reply),
        "intent": intent,
    })


@api_bp.route("/chat/history")
def api_chat_history():
    db = get_db()
    rows = db.execute(
        "SELECT sender, message, intent, created_at FROM chat_history "
        "ORDER BY id DESC LIMIT 40"
    ).fetchall()
    return jsonify(list(reversed([dict(r) for r in rows])))


# ---- Calculator -------------------------------------------------------------

@api_bp.route("/calculate", methods=["POST"])
def api_calculate():
    data = request.get_json(silent=True) or {}
    expression = data.get("expression", "")
    try:
        result = calculator.calculate(expression)
        return jsonify({"expression": expression, "result": result})
    except calculator.CalculatorError as exc:
        return jsonify({"error": str(exc)}), 400


# ---- Reminders --------------------------------------------------------------

@api_bp.route("/reminders", methods=["GET"])
def api_get_reminders():
    db = get_db()
    return jsonify(reminder.get_reminders(db))


@api_bp.route("/reminders", methods=["POST"])
def api_add_reminder():
    data = request.get_json(silent=True) or {}
    db = get_db()
    try:
        new_id = reminder.add_reminder(
            db, data.get("title", ""), data.get("due_date", ""), data.get("priority", "normal")
        )
        return jsonify({"id": new_id}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/reminders/<int:reminder_id>/toggle", methods=["PATCH"])
def api_toggle_reminder(reminder_id):
    db = get_db()
    try:
        new_state = reminder.toggle_done(db, reminder_id)
        return jsonify({"id": reminder_id, "done": bool(new_state)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@api_bp.route("/reminders/<int:reminder_id>", methods=["DELETE"])
def api_delete_reminder(reminder_id):
    db = get_db()
    deleted = reminder.delete_reminder(db, reminder_id)
    if not deleted:
        return jsonify({"error": "Reminder not found."}), 404
    return jsonify({"ok": True})


# ---- Notes ------------------------------------------------------------------

@api_bp.route("/notes", methods=["GET"])
def api_get_notes():
    return jsonify(list_notes())


@api_bp.route("/notes", methods=["POST"])
def api_add_note():
    data = request.get_json(silent=True) or {}
    try:
        filename = create_note(data.get("content", ""))
        return jsonify({"filename": filename}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/notes/<path:filename>", methods=["GET"])
def api_get_note(filename):
    try:
        content = read_note(filename)
        return jsonify({"filename": filename, "content": content})
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404


@api_bp.route("/notes/<path:filename>", methods=["DELETE"])
def api_delete_note(filename):
    if delete_note(filename):
        return jsonify({"ok": True})
    return jsonify({"error": "Note not found."}), 404


# ---- File hash scanner --------------------------------------------------------

@api_bp.route("/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "No file part in the request."}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No file selected."}), 400

    filename = secure_filename(file.filename)
    path = os.path.join(UPLOAD_DIR, filename)

    md5, sha1, sha256 = hashlib.md5(), hashlib.sha1(), hashlib.sha256()
    size = 0
    with open(path, "wb") as out:
        while True:
            chunk = file.stream.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                out.close()
                os.remove(path)
                return jsonify({"error": "File exceeds the 25MB scan limit."}), 413
            out.write(chunk)
            md5.update(chunk)
            sha1.update(chunk)
            sha256.update(chunk)

    db = get_db()
    db.execute(
        "INSERT INTO file_scans (filename, size_bytes, md5, sha1, sha256, uploaded_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (filename, size, md5.hexdigest(), sha1.hexdigest(), sha256.hexdigest(), datetime.now(timezone.utc).isoformat()),
    )
    db.commit()

    return jsonify({
        "filename": filename,
        "size_bytes": size,
        "md5": md5.hexdigest(),
        "sha1": sha1.hexdigest(),
        "sha256": sha256.hexdigest(),
    })


@api_bp.route("/uploads", methods=["GET"])
def api_uploads():
    db = get_db()
    rows = db.execute(
        "SELECT * FROM file_scans ORDER BY id DESC LIMIT 25"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


# ---- System status (real, derived numbers — not fake telemetry) -------------

@api_bp.route("/system-status")
def api_system_status():
    db = get_db()
    reminders_open = db.execute(
        "SELECT COUNT(*) AS c FROM reminders WHERE done = 0"
    ).fetchone()["c"]
    notes_count = len(list_notes())
    scans_count = db.execute("SELECT COUNT(*) AS c FROM file_scans").fetchone()["c"]
    messages_count = db.execute("SELECT COUNT(*) AS c FROM chat_history").fetchone()["c"]
    uptime_seconds = int(time.time() - APP_START_TIME)

    return jsonify({
        "uptime_seconds": uptime_seconds,
        "open_reminders": reminders_open,
        "notes_count": notes_count,
        "scans_count": scans_count,
        "messages_count": messages_count,
    })


# --------------------------------------------------------------------------
# Application factory
# --------------------------------------------------------------------------

def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("NEURO_X_SECRET", "neuro-x-dev-key-change-me")
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + (1024 * 1024)

    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(NOTES_DIR, exist_ok=True)
    init_db()

    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)
    app.teardown_appcontext(close_db)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
