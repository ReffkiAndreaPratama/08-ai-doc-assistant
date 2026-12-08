"use strict";

const chat = document.getElementById("chat");

function addMessage(text, who, extra) {
  const div = document.createElement("div");
  div.className = `msg ${who}`;
  div.textContent = text;
  if (extra) {
    const span = document.createElement("span");
    span.className = extra.className;
    span.textContent = extra.text;
    div.appendChild(span);
  }
  chat.appendChild(div);
  div.scrollIntoView({ behavior: "smooth", block: "end" });
  return div;
}

async function ask(question) {
  addMessage(question, "me");
  const thinking = addMessage("Thinking…", "bot");
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    const data = await res.json();
    thinking.firstChild.textContent = data.answer;
    const engine = document.createElement("span");
    engine.className = "engine";
    engine.textContent = `engine: ${data.engine}${data.grounded ? "" : " · no relevant passage found"}`;
    thinking.appendChild(engine);
    if (data.passages && data.passages.length) {
      const p = document.createElement("span");
      p.className = "passage";
      p.textContent = "Source: " + data.passages[0].text.slice(0, 220) + "…";
      thinking.appendChild(p);
    }
  } catch (e) {
    thinking.firstChild.textContent = "Sorry — the server could not be reached.";
  }
}

document.getElementById("ask-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const input = document.getElementById("question");
  const q = input.value.trim();
  if (!q) return;
  input.value = "";
  ask(q);
});

document.getElementById("summarize").addEventListener("click", async () => {
  addMessage("Summarize this document", "me");
  const thinking = addMessage("Reading…", "bot");
  try {
    const res = await fetch("/api/summary?n=5");
    const data = await res.json();
    thinking.firstChild.textContent = data.sentences.join(" ");
  } catch (e) {
    thinking.firstChild.textContent = "Sorry — the server could not be reached.";
  }
});

fetch("/api/meta").then((r) => r.json()).then((meta) => {
  document.getElementById("doc-name").textContent = meta.name;
  document.getElementById("doc-meta").textContent =
    `${meta.sentences} sentences · ${meta.chunks} passages indexed`;
}).catch(() => {});
