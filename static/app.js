"use strict";
/* Chat page for the multi-agent papers assistant. Vanilla JS, no build step.
   POST /api/chat streams Server-Sent Events (token, trace, citation, error, done); because it is a POST,
   the stream is read with fetch() + ReadableStream rather than EventSource. */

const $ = (selector) => document.querySelector(selector);
const els = {
  messages: $("#messages"), empty: $("#empty"), form: $("#composer"), query: $("#query"),
  send: $("#send"), stop: $("#stop"), reset: $("#reset"), trace: $("#trace"), citations: $("#citations"),
  web: $("#web-status"), session: $("#session-label"),
};

/* ---------- session ---------- */
const SESSION_KEY = "papers-assistant-session";
function storageGet(key) { try { return localStorage.getItem(key); } catch { return null; } }
function storageSet(key, value) { try { localStorage.setItem(key, value); } catch { /* private mode: session lasts until reload */ } }
function newSessionId() {
  const raw = (crypto.randomUUID && crypto.randomUUID()) || `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
  return raw.replace(/[^A-Za-z0-9-]/g, "").slice(0, 64);  // no "_": see SESSION_ID in src/api/app.py
}
let sessionId = storageGet(SESSION_KEY) || newSessionId();
storageSet(SESSION_KEY, sessionId);
function showSession() { els.session.textContent = `session ${sessionId.slice(0, 8)}`; }

/* ---------- safe markdown ---------- */
function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function unescapeHtml(html) {
  return html.replace(/&(amp|lt|gt|quot|#39);/g, (_, e) => ({ amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'" }[e]));
}

function paperChip(marker, id, where) {
  return `<a class="cite" href="https://arxiv.org/abs/${id}" target="_blank" rel="noopener" data-marker="${escapeHtml(marker)}" ` +
    `title="${escapeHtml(marker)}">arXiv:${id} · ${escapeHtml(where)}</a>`;
}

function webChip(marker, url) {
  let host = url;
  try { host = new URL(url).hostname.replace(/^www\./, ""); } catch { /* keep raw */ }
  return `<a class="cite web" href="${escapeHtml(url)}" target="_blank" rel="noopener" data-marker="${escapeHtml(marker)}" ` +
    `title="${escapeHtml(url)}">${escapeHtml(host)}</a>`;
}

/* One chip per citation. A bracket can hold several ("[arXiv:A, 2 Method, p.3; 4 Results, p.6]", "[web: u1; web: u2]");
   each chip gets the marker the server gives that citation (split_citations in src/agents/workers.py), so it
   finds its entry in the citations panel. `bracket` is HTML-escaped text; anything unexpected is left as is. */
function citationChips(bracket) {
  const raw = unescapeHtml(bracket);
  const parts = raw.slice(1, -1).split(";").map((p) => p.trim()).filter(Boolean);
  const single = parts.length === 1;
  const chips = [];
  let paper = null;
  for (const part of parts) {
    let m;
    if ((m = part.match(/^arXiv:(\d{4}\.\d{4,5}),\s*(.+)$/))) {
      paper = m[1];
      chips.push(paperChip(single ? raw : `[arXiv:${paper}, ${m[2].trim()}]`, paper, m[2].trim()));
    } else if ((m = part.match(/^web:\s*(https?:\/\/\S+)$/) || part.match(/^(https?:\/\/\S+)$/))) {
      chips.push(webChip(single ? raw : `[web: ${m[1]}]`, m[1]));
    } else if (paper) {
      chips.push(paperChip(`[arXiv:${paper}, ${part}]`, paper, part));
    } else {
      return bracket;
    }
  }
  return chips.join(" ");
}

function renderInline(raw) {
  const codeSpans = [];
  let html = escapeHtml(raw).replace(/`([^`]+)`/g, (_, code) => { codeSpans.push(code); return `\u0000${codeSpans.length - 1}\u0000`; });
  html = html
    .replace(/\[(?:arXiv|web):[^\]]+\]/g, citationChips)
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  return html.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codeSpans[Number(i)]}</code>`);
}

function renderMarkdown(markdown) {
  const out = [];
  const parts = String(markdown).split(/```(\w*)\n?([\s\S]*?)```/g);  // [text, lang, code, text, ...]
  for (let p = 0; p < parts.length; p += 3) {
    out.push(renderBlocks(parts[p]));
    if (p + 2 < parts.length) out.push(`<pre><code>${escapeHtml(parts[p + 2].replace(/\n$/, ""))}</code></pre>`);
  }
  return out.join("");
}

function renderBlocks(text) {
  const lines = text.split("\n");
  const html = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => renderInline(c.trim()));
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      html.push(`<table><thead><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${
        rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) { html.push(`<h${Math.min(heading[1].length + 2, 4)}>${renderInline(heading[2])}</h${Math.min(heading[1].length + 2, 4)}>`); i++; continue; }
    if (/^\s*([-*•]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items = [];
      while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) {
        items.push(renderInline(lines[i].replace(/^\s*([-*•]|\d+[.)])\s+/, "")));
        i++;
      }
      html.push(`<${ordered ? "ol" : "ul"}>${items.map((it) => `<li>${it}</li>`).join("")}</${ordered ? "ol" : "ul"}>`);
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|\s*([-*•]|\d+[.)])\s|\s*\|)/.test(lines[i])) para.push(lines[i++]);
    if (para.length) html.push(`<p>${renderInline(para.join(" "))}</p>`);
    else { html.push(`<p>${renderInline(lines[i])}</p>`); i++; }
  }
  return html.join("");
}

/* ---------- trace descriptions ---------- */
const PROGRESS = {
  rag_retrieval: "Searching the papers…", paper_fetch: "Reading the paper…", sql_query: "Querying the metadata database…",
  sql_schema: "Reading the database schema…", mcp_tool_call: "Searching the web through Tavily MCP…",
};
const AGENT_NAMES = { research: "Research", data: "Data", summary: "Summary" };
const shortModel = (model) => (model || "").replace("claude-", "").replace("-5-5", " 5.5");
const fmtSeconds = (s) => (s == null ? "–" : `${Number(s).toFixed(s < 10 ? 2 : 1)} s`);

function describe(ev) {
  switch (ev.type) {
    case "plan": return `Plan: ${ev.steps.map((s) => s.agent).join(" → ")} — ${ev.reason || ""}`;
    case "agent_route": return `→ ${ev.next_agent}: ${ev.reason}`;
    case "llm_route": return `${ev.node}: ${ev.model} (${ev.provider}) · rule ${ev.rule}${ev.attempt === 2 ? " · FALLBACK" : ""} — ${ev.reason} [${ev.prompt_tokens} tok]`;
    case "llm_done": return `${ev.model}: ${ev.input_tokens} in / ${ev.output_tokens} out tokens, $${Number(ev.cost_usd).toFixed(5)}`;
    case "rag_retrieval": {
      const hits = (ev.result && ev.result.hits) || [];
      return `${ev.prefetch ? "pre-fetch: " : ""}search_papers(${JSON.stringify(ev.args.query || "")}${ev.args.arxiv_id ? `, in ${ev.args.arxiv_id}` : ""}) ${ev.ok ? `→ ${hits.slice(0, 3).map((h) => `${h.citation} ${h.score}`).join("; ")}` : `failed: ${ev.error}`}`;
    }
    case "paper_fetch": return `${ev.prefetch ? "pre-fetch: " : ""}get_paper(${JSON.stringify(ev.args.paper || "")}${ev.args.section ? `, §${ev.args.section}` : ""}) ${ev.ok ? `→ ${(ev.result && ev.result.title) || ""}${ev.result && ev.result.truncated ? " (truncated)" : ""}` : `failed: ${ev.error}`}`;
    case "mcp_tool_call": {
      const urls = (ev.result && ev.result.urls) || [];
      const arg = ev.args.query || (ev.args.urls ? String(ev.args.urls) : "");
      return `[MCP ${ev.mcp_server}] ${ev.agent} → ${ev.tool}(${JSON.stringify(arg).slice(0, 90)}) ${ev.ok ? `→ ${urls.length} result(s)` : `failed: ${ev.error || "see details"}`}`;
    }
    case "sql_query": return `run_sql: ${(ev.args.sql || "").slice(0, 140)} ${ev.ok ? `→ ${(ev.result && ev.result.row_count) ?? "?"} row(s)` : `failed`}`;
    case "sql_schema": return "describe_schema()";
    case "agent_start": return `${AGENT_NAMES[ev.agent] || ev.agent} agent (step ${ev.step}/${ev.of}) started: ${ev.task}`;
    case "agent_end": return `${AGENT_NAMES[ev.agent] || ev.agent} agent ${ev.ok ? "finished" : "FAILED"}; tools: ${ev.tools_used.join(", ") || "none"}`;
    case "error": return `${ev.where || "error"}${ev.agent ? ` (${ev.agent})` : ""}: ${ev.message}`;
    case "final": return `Final answer: ${ev.mode}; ${ev.citations} citation(s); ${ev.failed_steps} failed step(s)`;
    case "retract": return "Discarded text written before a tool call (not part of the answer)";
    default: return JSON.stringify(ev);
  }
}

/* ---------- one question/answer turn ---------- */
let turnCount = 0;

class Turn {
  constructor(question, { restored = false } = {}) {
    this.number = ++turnCount;
    els.empty.hidden = true;
    const user = document.createElement("div");
    user.className = "msg user";
    user.textContent = question;
    this.root = document.createElement("div");
    this.root.className = "msg assistant";
    this.root.innerHTML = `<div class="route-card"></div><div class="progress"></div><div class="answer"></div><div class="notices"></div><div class="metrics"></div>`;
    [this.card, this.progress, this.answer, this.notices, this.metrics] = this.root.children;
    els.messages.append(user, this.root);
    this.segments = new Map();
    this.retracted = new Set();
    this.models = new Map();  // node|model|rule -> {count, provider, reason, fallback}
    this.plan = null;
    this.renderQueued = false;
    if (restored) {
      this.card.textContent = "Restored from this session's saved conversation";
    } else {
      this.progress.textContent = "Planning…";
      this.traceGroup(question);
      this.citationGroup(question);
    }
    this.scroll();
  }

  scroll() { els.messages.scrollTop = els.messages.scrollHeight; }

  traceGroup(question) {
    const sep = document.createElement("li");
    sep.className = "turn-sep";
    sep.textContent = `Turn ${this.number}: ${question.slice(0, 70)}`;
    els.trace.append(sep);
  }

  citationGroup(question) {
    this.citeSep = document.createElement("li");
    this.citeSep.className = "turn-sep";
    this.citeSep.textContent = `Turn ${this.number}: ${question.slice(0, 70)}`;
    this.citeSep.hidden = true;
    els.citations.append(this.citeSep);
  }

  renderCard() {
    const parts = [];
    if (this.plan) {
      parts.push(this.plan.steps.map((s) => `<span class="agent-chip" title="${escapeHtml(s.task)}">${escapeHtml(AGENT_NAMES[s.agent] || s.agent)}</span>`).join('<span class="arrow">→</span>'));
    }
    for (const [key, m] of this.models) {
      const node = key.split("|")[0];
      parts.push(`<span class="model-chip ${m.provider}${m.fallback ? " fallback" : ""}" title="${escapeHtml(m.reason)}">${escapeHtml(node)}: ${escapeHtml(shortModel(m.model))}${m.count > 1 ? ` ×${m.count}` : ""} · ${escapeHtml(m.rule)}</span>`);
    }
    if (this.plan && this.plan.reason) parts.push(`<span class="why">Why: ${escapeHtml(this.plan.reason)}</span>`);
    this.card.innerHTML = parts.join(" ");
  }

  onTrace(ev) {
    if (ev.type === "retract") { this.retracted.add(ev.segment); this.queueRender(); }
    if (ev.type === "plan") { this.plan = ev; this.renderCard(); this.progress.textContent = `Planned: ${ev.steps.map((s) => AGENT_NAMES[s.agent] || s.agent).join(" → ")}`; }
    if (ev.type === "llm_route") {
      const key = `${ev.node}|${ev.model}|${ev.rule}`;
      const entry = this.models.get(key) || { count: 0, provider: ev.provider, model: ev.model, rule: ev.rule, reason: ev.reason, fallback: ev.attempt === 2 };
      entry.count += 1;
      this.models.set(key, entry);
      this.renderCard();
      if (ev.node === "finalize" && !this.segments.size) this.progress.textContent = "Combining the agents' results…";
    }
    if (ev.type === "agent_start" && !this.segments.size) this.progress.textContent = `${AGENT_NAMES[ev.agent] || ev.agent} agent is working…`;
    if (PROGRESS[ev.type] && !this.segments.size) this.progress.textContent = PROGRESS[ev.type];
    this.addTraceRow(ev);
  }

  addTraceRow(ev) {
    const li = document.createElement("li");
    const failed = ev.ok === false || ev.type === "error";
    li.className = `event${failed ? " failed" : ""}`;
    const badge = ev.type === "llm_done" ? "llm_route" : ev.type;
    const latency = ev.latency_s != null ? fmtSeconds(ev.latency_s) : "";
    li.innerHTML = `<details><summary><span class="badge ${escapeHtml(badge)}">${escapeHtml(ev.type)}</span>` +
      `<span class="text">${escapeHtml(describe(ev))}</span><span class="lat">${latency}</span></summary>` +
      `<pre>${escapeHtml(JSON.stringify(ev, null, 2))}</pre></details>`;
    els.trace.append(li);
    els.trace.scrollTop = els.trace.scrollHeight;
  }

  onToken(data) {
    this.progress.textContent = "";
    this.segments.set(data.segment, (this.segments.get(data.segment) || "") + data.text);
    this.queueRender();
  }

  queueRender() {
    if (this.renderQueued) return;
    this.renderQueued = true;
    requestAnimationFrame(() => {
      this.renderQueued = false;
      const text = [...this.segments].filter(([seg]) => !this.retracted.has(seg)).map(([, t]) => t).join("\n\n");
      this.answer.innerHTML = renderMarkdown(text);
      this.scroll();
    });
  }

  onCitation(c) {
    this.citeSep.hidden = false;
    const li = document.createElement("li");
    li.dataset.marker = c.marker;
    if (c.kind === "paper") {
      // Source chunks: the retrieved passages this citation marker was copied from (open to read them).
      const chunks = (c.chunks || []).map((ch) => `<details class="chunk"><summary>source chunk ${escapeHtml(ch.chunk_id)}</summary>` +
        `<p>${escapeHtml(ch.text)}…</p></details>`).join("");
      li.innerHTML = `<a href="${escapeHtml(c.url)}" target="_blank" rel="noopener">arXiv:${escapeHtml(c.arxiv_id)}</a> ` +
        `${escapeHtml(c.title || "")}<div class="where">§ ${escapeHtml(c.section)}${c.pages ? ` · p.${escapeHtml(c.pages)}` : ""}</div>${chunks}`;
    } else {
      const link = /^https?:\/\//i.test(c.url) ? `<a href="${escapeHtml(c.url)}" target="_blank" rel="noopener">${escapeHtml(c.url)}</a>` : escapeHtml(c.url);
      li.innerHTML = `${link}<div class="where">web result (Tavily MCP)</div>`;
    }
    if (!c.verified) li.insertAdjacentHTML("beforeend", '<div class="unverified">⚠ not among the sources this agent retrieved</div>');
    els.citations.append(li);
  }

  notice(message, fatal) {
    const div = document.createElement("div");
    div.className = `notice${fatal ? " fatal" : ""}`;
    div.textContent = message;
    this.notices.append(div);
    this.scroll();
  }

  onDone(done) {
    this.progress.textContent = "";
    this.segments = new Map([["final", done.answer || ""]]);  // the server's final answer is authoritative
    this.retracted.clear();
    this.queueRender();
    const t = done.timing || {};
    const providers = (done.providers || []).map((p) => (p === "openai" ? "OpenAI" : "Anthropic")).join(" + ");
    this.metrics.textContent = `Answered in ${fmtSeconds(t.total_s)} · first answer token ${fmtSeconds(t.ttft_s)} · ` +
      `${done.llm_calls} model call(s) · $${Number(done.cost_usd || 0).toFixed(4)}${providers ? ` · ${providers}` : ""}`;
    this.metrics.title = `LLM ${fmtSeconds(t.llm_s)} · retrieval ${fmtSeconds(t.retrieval_s)} · web ${fmtSeconds(t.web_s)} · SQL ${fmtSeconds(t.sql_s)}`;
  }

  restore(answer) { this.answer.innerHTML = renderMarkdown(answer); this.scroll(); }
}

/* ---------- streaming ---------- */
let controller = null;

function setStreaming(active) {
  els.send.disabled = active;
  els.query.disabled = active;
  els.stop.hidden = !active;
  document.querySelectorAll(".example").forEach((b) => { b.disabled = active; });
}

function handleFrame(turn, frame) {
  let event = "message";
  const data = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith(":")) continue;  // heartbeat comment
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (!data.length) return;
  const payload = JSON.parse(data.join("\n"));
  if (event === "token") turn.onToken(payload);
  else if (event === "trace") turn.onTrace(payload);
  else if (event === "citation") turn.onCitation(payload);
  else if (event === "error") turn.notice(payload.message, payload.fatal);
  else if (event === "done") turn.onDone(payload);
}

async function ask(question) {
  const turn = new Turn(question);
  setStreaming(true);
  controller = new AbortController();
  let finished = false;
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: question, session_id: sessionId }),
      signal: controller.signal,
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || body);
      throw new Error(`The server rejected the request (${response.status}): ${detail}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        handleFrame(turn, frame);
        if (frame.startsWith("event: done")) finished = true;
      }
    }
    if (!finished) turn.notice("The connection closed before the answer finished.", true);
  } catch (error) {
    turn.progress.textContent = "";
    turn.notice(error.name === "AbortError" ? "Stopped." : `Request failed: ${error.message}`, error.name !== "AbortError");
  } finally {
    controller = null;
    setStreaming(false);
    els.query.focus();
  }
}

/* ---------- page wiring ---------- */
els.form.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = els.query.value.trim();
  if (!question || controller) return;
  els.query.value = "";
  ask(question);
});

els.query.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); els.form.requestSubmit(); }
});

els.stop.addEventListener("click", () => { if (controller) controller.abort(); });

document.querySelectorAll(".example").forEach((button) => button.addEventListener("click", () => {
  els.query.value = button.textContent;
  els.form.requestSubmit();
}));

els.messages.addEventListener("click", (event) => {
  const chip = event.target.closest(".cite");
  if (!chip) return;
  const item = [...els.citations.querySelectorAll("li[data-marker]")].reverse().find((li) => li.dataset.marker === chip.dataset.marker);
  if (!item) return;  // no panel entry: let the link open
  event.preventDefault();
  item.scrollIntoView({ behavior: "smooth", block: "center" });
  item.classList.add("flash");
  setTimeout(() => item.classList.remove("flash"), 1200);
});

els.reset.addEventListener("click", async () => {
  if (controller) controller.abort();
  const old = sessionId;
  sessionId = newSessionId();
  storageSet(SESSION_KEY, sessionId);
  showSession();
  fetch("/api/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: old }) }).catch(() => {});
  els.messages.querySelectorAll(".msg").forEach((node) => node.remove());
  els.trace.replaceChildren();
  els.citations.replaceChildren();
  els.empty.hidden = false;
  turnCount = 0;
  els.query.focus();
});

async function init() {
  showSession();
  try {
    const health = await (await fetch("/api/health")).json();
    els.web.textContent = `web search: ${health.web_search}`;
    els.web.className = `pill ${health.web_search === "available" ? "ok" : "off"}`;
    els.web.title = `Models: ${Object.values(health.models).join(", ")} · ${health.papers_index_chunks} indexed chunks · state: ${health.state_backend}`;
  } catch { els.web.textContent = "server unreachable"; els.web.className = "pill off"; }
  try {
    const { messages } = await (await fetch(`/api/history?session_id=${encodeURIComponent(sessionId)}`)).json();
    // Pair by role, not by position: a question that was stopped or failed before answering has no reply.
    for (let i = 0; i < messages.length; i++) {
      if (messages[i].role !== "user") continue;
      const turn = new Turn(messages[i].text, { restored: true });
      if (messages[i + 1] && messages[i + 1].role === "assistant") turn.restore(messages[++i].text);
      else turn.restore("*(No answer: this question was stopped or failed before it finished.)*");
    }
    requestAnimationFrame(() => { els.messages.scrollTop = els.messages.scrollHeight; });  // after layout
  } catch { /* no history yet */ }
  els.query.focus();
}

init();
