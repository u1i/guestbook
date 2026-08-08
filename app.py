"""
Guestbook — one program, one port.

This single server does both jobs:

  1. It serves the FRONTEND — the HTML, CSS and JavaScript in static/.
     That is all the browser gets, and anyone can read every line of it.
  2. It serves the API — /api/messages, which does the actual storing.

That split still matters, and it is still the lesson: the browser cannot
store anything and cannot be trusted with a secret. The Upstash token and
the optional AI key live HERE, in this file, on the server. They never
reach the browser. That is *why* backends exist.

What changed from the two-project version: both halves now come from the
same address. In Google Cloud Shell, Web Preview forwards exactly ONE port
to your browser, and "localhost" inside browser JavaScript means YOUR
laptop, not the Cloud Shell machine. So a page previewed on 8081 could
never reach a backend on "localhost:8080". Serving both on 8080 makes the
page and the API the same origin, so the frontend just calls "/api/messages"
with no address at all, and it works everywhere unchanged.

Storage:
  - If UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN are set,
    messages are stored in Upstash Redis over its REST API (plain HTTP,
    the same style of call you used with ntfy).
  - If they are not set, messages are kept in memory and lost on restart,
    so the app still runs with zero setup.
"""

import os
import json
import datetime
import urllib.parse

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, "static")

# ---------------------------------------------------------------------------
# Configuration — read from environment or a .env file.
# Only two variables are needed to run against real storage.
# ---------------------------------------------------------------------------

def load_dotenv(path=os.path.join(HERE, ".env")):
    """Minimal .env loader so we don't need an extra dependency."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            # values may be quoted (UPSTASH_URL="https://...") — drop the quotes,
            # otherwise they end up inside the URL and the request has no scheme
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            # don't overwrite a variable already set in the real environment
            if key and key not in os.environ:
                os.environ[key] = value

load_dotenv()

# These two secrets live on the server and never reach the browser.
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "").rstrip("/")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

# Optional AI reply. Off unless a key is provided.
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-4o-mini")

PORT = int(os.environ.get("PORT", "8080"))

LIST_KEY = "guestbook"          # the Redis list we push messages into
MAX_NAME = 40
MAX_TEXT = 280


# ---------------------------------------------------------------------------
# Storage layer — two implementations behind one small interface.
# ---------------------------------------------------------------------------

class MemoryStore:
    """Fallback store. Messages live in a list in memory and vanish on restart."""

    def __init__(self):
        self._messages = []

    def add_message(self, msg: dict):
        self._messages.append(msg)

    def get_messages(self):
        return list(self._messages)


class UpstashStore:
    """
    Stores messages in Upstash Redis via its REST API.

    Upstash exposes Redis over plain HTTP: you send a command as a URL path
    with a Bearer token. We use RPUSH to add and LRANGE to read a list.
    Note the token is sent from here, the server — never from the browser.
    """

    def __init__(self, url: str, token: str):
        self.url = url
        self.headers = {"Authorization": f"Bearer {token}"}

    def _command(self, *args) -> dict:
        # Upstash REST: https://<url>/<cmd>/<arg1>/<arg2>...
        path = "/".join(urllib.parse.quote(str(a), safe="") for a in args)
        resp = httpx.post(f"{self.url}/{path}", headers=self.headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def add_message(self, msg: dict):
        self._command("RPUSH", LIST_KEY, json.dumps(msg))

    def get_messages(self):
        result = self._command("LRANGE", LIST_KEY, 0, -1)
        raw = result.get("result", []) or []
        messages = []
        for item in raw:
            try:
                messages.append(json.loads(item))
            except (json.JSONDecodeError, TypeError):
                continue
        return messages


# Choose the store at startup based on whether Upstash credentials exist.
if UPSTASH_URL and UPSTASH_TOKEN:
    store = UpstashStore(UPSTASH_URL, UPSTASH_TOKEN)
    STORAGE_MODE = "Upstash"
else:
    store = MemoryStore()
    STORAGE_MODE = "in-memory (messages reset on restart)"

AI_MODE = "on" if LLM_API_KEY else "off"


# ---------------------------------------------------------------------------
# Optional AI reply — one plain HTTP call to an LLM.
# This is just another backend API call. The key stays on the server.
# ---------------------------------------------------------------------------

def generate_reply(name: str, text: str) -> str:
    """Ask an LLM for a one-line friendly reply. Never raises to the caller."""
    try:
        resp = httpx.post(
            f"{LLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {LLM_API_KEY}"},
            json={
                "model": LLM_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": "You reply to guestbook messages in one short, warm, friendly sentence.",
                    },
                    {"role": "user", "content": f"{name} wrote: {text}"},
                ],
                "max_tokens": 60,
            },
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        # An AI failure must never break posting a message.
        return ""


# ---------------------------------------------------------------------------
# The API
#
# No CORS middleware here, and that is worth noticing. The page and the API
# now come from the same origin, so the browser has nothing to complain
# about. CORS was only ever needed because the two halves lived at two
# different addresses.
# ---------------------------------------------------------------------------

app = FastAPI(title="Guestbook")


class NewMessage(BaseModel):
    name: str = Field(default="Anonymous")
    text: str


@app.get("/api/messages")
def list_messages():
    """Return every message, oldest first."""
    return {"messages": store.get_messages()}


@app.post("/api/messages")
def post_message(msg: NewMessage):
    name = (msg.name or "Anonymous").strip()[:MAX_NAME] or "Anonymous"
    text = (msg.text or "").strip()[:MAX_TEXT]
    if not text:
        raise HTTPException(status_code=400, detail="Message text is required.")

    record = {
        "name": name,
        "text": text,
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
    }

    if LLM_API_KEY:
        reply = generate_reply(name, text)
        if reply:
            record["reply"] = reply

    store.add_message(record)
    return record


# Health check — handy for the class ("is my server actually up?")
@app.get("/api/health")
def health():
    return {"status": "ok", "storage": STORAGE_MODE, "ai_replies": AI_MODE}


# ---------------------------------------------------------------------------
# The frontend
#
# Mounted LAST and at "/", so it catches everything the /api routes above
# did not. html=True means "/" serves static/index.html.
# ---------------------------------------------------------------------------

class NoCacheStatic(StaticFiles):
    """Serve static files with caching off, so edits show up on reload."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-store"
        return resp


app.mount("/", NoCacheStatic(directory=STATIC_DIR, html=True), name="static")


def port_is_free(port: int) -> bool:
    """Check the port before we start, so we can explain it if it's taken."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


if __name__ == "__main__":
    import uvicorn

    # A very common classroom snag: an older copy is still running. Say so
    # plainly instead of dumping a traceback.
    if not port_is_free(PORT):
        print(f"Port {PORT} is already in use — something else is on it,")
        print("most likely a copy of this server you started earlier.")
        print("Stop that one, or use a different port:")
        print(f"    PORT={PORT + 1} python app.py")
        raise SystemExit(1)

    # flush=True so these lines appear before uvicorn's own logging, even
    # when the output is piped to a file.
    print("=" * 62, flush=True)
    print(f"Guestbook running on port {PORT} — page AND api, one program.", flush=True)
    print(f"Storage:    {STORAGE_MODE}", flush=True)
    print(f"AI replies: {AI_MODE}", flush=True)
    print(f"In Cloud Shell, click 'Web Preview' -> 'Preview on port {PORT}'.", flush=True)
    print(f"Try it:  curl localhost:{PORT}/api/health", flush=True)
    print("=" * 62, flush=True)

    uvicorn.run(app, host="0.0.0.0", port=PORT)
