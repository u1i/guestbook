# Guestbook

A shared wall you can sign. One program, one port: it serves the web page
**and** the API that stores the messages.

```
git clone <this-repo>
cd guestbook
pip install -r requirements.txt
python app.py
```

Then click **Web Preview** in Cloud Shell and choose **Preview on port 8080**.
That's it — no addresses to configure, nothing to edit.

## What's frontend and what's backend

Both halves are still here, and the line between them is still the lesson.

- **Frontend** — `static/index.html`, `static/style.css`, `static/app.js`.
  This is everything the browser gets. Open the page, hit View Source, and you
  can read all of it. That is exactly why it must not hold a secret.
- **Backend** — `app.py`. It does the storing, and it holds the credentials:
  the Upstash token and the optional AI key. They live on the server and never
  reach the browser. **That is why backends exist.**

A browser cannot store anything for everyone, and cannot keep a secret. So the
page sends your message to the server, and the server stores it.

## Talk to it directly

Before you even open the page, poke the API with `curl`, the same way we hit
other APIs:

```
curl localhost:8080/api/health
curl localhost:8080/api/messages
curl -X POST localhost:8080/api/messages \
  -H "Content-Type: application/json" \
  -d '{"name":"Uli","text":"hello from the terminal"}'
```

You just used the app with no web page at all. The page does exactly this,
only from JavaScript.

## Why one port, not two

This started as two separate projects — a frontend on 8081 and a backend on
8080 — and in Cloud Shell it broke. Worth understanding, because the reason is
a real thing you'll hit again:

- Cloud Shell's **Web Preview forwards one port** to your browser at a time.
  Preview 8081 and the browser has no route to 8080.
- Worse, `localhost` in JavaScript means **your own laptop**, not the Cloud
  Shell machine. The old frontend called `http://localhost:8080`, so the
  browser looked for a server on the laptop, found nothing, and said
  *"Could not post. Is the backend running?"* — while the backend was up and
  answering `curl` on the Cloud Shell box perfectly happily.

Serving both from one port fixes it, because now the page and the API share an
origin. Look at the fetch call in `app.js`:

```js
const res = await fetch("/api/messages");
```

No host, no port, no scheme. A path starting with `/` means *the same place
this page came from* — so it works on localhost, through Web Preview, and on a
real domain, with no change. Two other problems disappeared with it:

- **No CORS.** `app.py` needs no `CORSMiddleware`. Cross-origin permission was
  only ever required because the two halves lived at two different addresses.
- **Nothing to configure.** The old version made you paste your Cloud Shell
  URL into a `<script>` tag in the HTML.

Separating frontend and backend across two servers is a real and common
architecture — but it is a *deployment* decision that costs you CORS, config,
and two things to keep running. One origin is the simpler default.

## Make messages persist (optional)

Out of the box it needs no setup at all: with no credentials it keeps messages
in memory, so they reset when you restart. Fine for trying it out.

For real storage shared across everyone hitting your server, create an Upstash
Redis database (free tier), copy `.env.example` to `.env`, and fill in:

```
UPSTASH_REDIS_REST_URL=...
UPSTASH_REDIS_REST_TOKEN=...
```

Restart. It will say `Storage: Upstash` on startup and your messages will
survive restarts.

### Look at the data in Redis

Open the Upstash console for your database (or `redis-cli`) and inspect the
`guestbook` key directly. Messages are stored as a Redis **list**, one JSON
string per message, added with `RPUSH`.

That matters for which commands work: `GET guestbook` fails with
`WRONGTYPE Operation against a key holding the wrong kind of value`, because
`GET` only reads string keys. Use the list commands instead:

```
LRANGE guestbook 0 -1     # every message, oldest first (what the server does)
LRANGE guestbook -5 -1    # the last 5 messages
LLEN guestbook            # how many messages there are
LINDEX guestbook 0        # the single oldest message
TYPE guestbook            # confirms it is a list
DEL guestbook             # wipe the guestbook
```

## AI replies (optional)

Add an `LLM_API_KEY` to `.env` and each new message gets a one-line friendly
reply. It's just one more HTTP call, made from the server — note that the key
stays in `.env` and never goes near the browser. Leave the key out and the
feature is simply off.

## Running on a different port

```
PORT=9000 python app.py
```
