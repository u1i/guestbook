// Guestbook frontend.
//
// This page stores nothing. It asks the server for messages and sends new
// ones. The server does the storing, and holds the credentials.
//
// Notice there is no server address anywhere below — just "/api/messages".
// A URL starting with "/" means "same place this page came from", whatever
// that place happens to be: localhost, a Cloud Shell Web Preview URL, or a
// real domain. Nothing to configure, nothing to change when you deploy.

const nameEl = document.getElementById("name");
const textEl = document.getElementById("text");
const postBtn = document.getElementById("post");
const statusEl = document.getElementById("status");
const wallEl = document.getElementById("wall");
const emptyEl = document.getElementById("empty");

let lastSeen = null;

// Render the whole wall from a list of messages.
function render(messages) {
  // Remove existing entries (but keep the empty-state node reference).
  wallEl.querySelectorAll(".entry").forEach((n) => n.remove());

  if (!messages.length) {
    emptyEl.style.display = "";
    return;
  }
  emptyEl.style.display = "none";

  for (const m of messages) {
    const entry = document.createElement("article");
    entry.className = "entry";

    const meta = document.createElement("div");
    meta.className = "meta";
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = m.name || "Anonymous"; // textContent, never innerHTML
    meta.appendChild(who);
    if (m.ts) {
      meta.appendChild(document.createTextNode("  ·  " + m.ts));
    }

    const body = document.createElement("div");
    body.className = "body";
    body.textContent = m.text || ""; // user text rendered as text, not HTML

    entry.appendChild(meta);
    entry.appendChild(body);

    if (m.reply) {
      const reply = document.createElement("div");
      reply.className = "reply";
      const label = document.createElement("span");
      label.className = "reply-label";
      label.textContent = "Reply";
      const replyText = document.createElement("span");
      replyText.textContent = m.reply;
      reply.appendChild(label);
      reply.appendChild(replyText);
      entry.appendChild(reply);
    }

    wallEl.appendChild(entry);
  }
}

async function load() {
  try {
    const res = await fetch("/api/messages");
    if (!res.ok) throw new Error("bad response");
    const data = await res.json();
    const messages = data.messages || [];
    // Only re-render when something actually changed, so polling stays
    // cheap and the page doesn't flicker every few seconds.
    const seen = JSON.stringify(messages);
    if (seen !== lastSeen) {
      lastSeen = seen;
      render(messages);
    }
    if (statusEl.textContent === "Cannot reach the server.") {
      statusEl.textContent = "";
    }
  } catch (err) {
    statusEl.textContent = "Cannot reach the server.";
  }
}

async function post() {
  const name = nameEl.value.trim();
  const text = textEl.value.trim();
  if (!text) {
    statusEl.textContent = "Write a message first.";
    return;
  }
  postBtn.disabled = true;
  statusEl.textContent = "Posting…";
  try {
    const res = await fetch("/api/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, text }),
    });
    if (!res.ok) throw new Error("bad response");
    textEl.value = "";
    statusEl.textContent = "";
    await load();
  } catch (err) {
    statusEl.textContent = "Could not post. Is the server still running?";
  } finally {
    postBtn.disabled = false;
  }
}

postBtn.addEventListener("click", post);

// First load, then poll every few seconds so messages from other people
// appear. This is what makes the shared wall feel alive in class.
load();
setInterval(load, 4000);
