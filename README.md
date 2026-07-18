# NEURO-X

Offline, cybersecurity-themed AI assistant built with Flask. Rule-based
chatbot, AST-sandboxed calculator, SQLite reminders, file-based notes,
and a real MD5/SHA1/SHA256 file hash scanner — no external AI API calls,
no API keys needed. Voice in/out runs client-side via the browser's
Web Speech API.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

Then open **http://localhost:5000** in Chrome or Edge (best Web Speech
API support for the mic button on the Comm Link page).

`database.db` is created automatically on first run — nothing to set up.

## Pages

- `/` — landing page with boot sequence + matrix rain
- `/dashboard` — calculator, reminders, notes, file hash scanner, live status
- `/chatbot` — full terminal-style chat with voice input/output

## Project layout

```
NEURO-X/
├── app.py              # Flask app factory + all routes/blueprints
├── database.db          # created automatically on first run
├── requirements.txt
├── templates/            # index, dashboard, chatbot, base layout
├── static/
│   ├── css/style.css     # cyberpunk HUD theme
│   ├── js/                # boot sequence, matrix rain, dashboard + chat logic
│   └── images/
├── models/
│   ├── chatbot.py        # rule-based conversational engine
│   ├── speech.py         # text/voice intent parsing
│   ├── calculator.py     # AST-sandboxed safe evaluator
│   └── reminder.py       # reminder CRUD (SQLite)
├── uploads/               # scanned files land here
└── notes/                 # notes are saved as plain .md files here
```

## Try these in the Comm Link chat

- `hello`
- `give me a security tip`
- `calculate sqrt(144) + 5^2`
- `remind me to submit assignment at 6pm`
- `note: revise networking chapter before exam`
- `tell me a joke`
