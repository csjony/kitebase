import "./style.css";
import { Store, type Hit, type Mode } from "./db";
import { fnv1a, words } from "./embed";

const BASE = import.meta.env.BASE_URL;

// The demo's clients mirror an access file: each token reads some spaces.
const CLIENTS = [
  { id: "local", label: "Local, stdio", note: "No access file: one person on their own machine reads every space.", spaces: null as string[] | null },
  { id: "support-assistant", label: "support-assistant", note: "A token for the support team's assistant.", spaces: ["support", "sales"] },
  { id: "eng-bot", label: "eng-bot", note: "A token for an engineering chat bot.", spaces: ["engineering"] },
  { id: "people-ops", label: "people-ops", note: "A token for HR's assistant.", spaces: ["people"] },
];

const SUGGESTED = [
  "How many vacation days do I get a year?",
  "Can I deploy on Friday afternoon?",
  "Someone pasted a password in Slack, what do I do?",
  "Who has to approve a 15% discount?",
  "A customer is angry and threatening to cancel",
  "next_cursor",
];
// How a suggestion reads on its button, where the question alone wouldn't say why it's there.
const LABEL: Record<string, string> = { next_cursor: "An exact name from the docs: next_cursor" };
const STOP = new Set(["the", "and", "get", "how", "who", "what", "for", "does", "can", "you", "are", "has", "have", "with", "from", "that", "this", "our"]);

const state = {
  client: CLIENTS[0]!,
  mode: "hybrid" as Mode,
  tab: "ask" as "ask" | "evals" | "connect",
  log: [] as { q: string; mode: Mode; client: string; spaces: string[]; hits: Hit[]; ms: number; note: string | null }[],
  open: null as { space: string; path: string; from: number; to: number } | null,
};

let store: Store;
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

function allowed(): string[] {
  return state.client.spaces ?? store.spaces;
}

// A snippet reads as prose: Markdown's bold and code marks are dropped (the document pane keeps them).
const plain = (t: string) => t.replace(/\*\*(.+?)\*\*/g, "$1").replace(/`([^`]+)`/g, "$1");

function highlight(text: string, q: string): string {
  const terms = new Set(words(q).filter((w) => w.length > 2 && !STOP.has(w)));
  return esc(text).replace(/[A-Za-z0-9]+/g, (w) => (terms.has(w.toLowerCase()) ? `<mark>${w}</mark>` : w));
}

async function ask(q: string) {
  q = q.trim();
  if (!q) return;
  const spaces = allowed();
  const { hits, ms } = await store.search(q, spaces, state.mode, 5);
  const note = hits.length ? null : "Nothing in the docs matched. Say so rather than guessing.";
  state.log.unshift({ q, mode: state.mode, client: state.client.id, spaces, hits, ms, note });
  state.open = hits[0] ? { space: hits[0].space, path: hits[0].path, from: hits[0].line_start, to: hits[0].line_end } : null;
  render();
}

function header() {
  return `
  <header>
    <div class="brand"><span class="kite" aria-hidden="true">◆</span> Kitebase</div>
    <nav role="tablist">
      ${(["ask", "evals", "connect"] as const)
        .map((t) => `<button role="tab" aria-selected="${state.tab === t}" data-tab="${t}">${{ ask: "Try it", evals: "Evals", connect: "Connect an assistant" }[t]}</button>`)
        .join("")}
    </nav>
    <a class="gh" href="https://github.com/csjony/kitebase">Code on GitHub</a>
  </header>`;
}

function askView() {
  const c = state.client;
  return `
  <section class="ask">
    <aside class="side">
      <h3>Connection</h3>
      <label class="sr" for="client">Client</label>
      <select id="client">${CLIENTS.map((x) => `<option value="${x.id}" ${x.id === c.id ? "selected" : ""}>${x.label}</option>`).join("")}</select>
      <p class="muted">${esc(c.note)}</p>
      <div class="spaces">${store.spaces
        .map((s) => `<span class="space ${allowed().includes(s) ? "on" : "off"}" title="${allowed().includes(s) ? "readable" : "not readable with this token"}">${s}</span>`)
        .join("")}</div>
      <h3>Retriever</h3>
      <div class="seg" role="radiogroup" aria-label="Retriever">
        ${(["hybrid", "vector", "keyword"] as Mode[]).map((m) => `<button role="radio" aria-checked="${state.mode === m}" data-mode="${m}">${m}</button>`).join("")}
      </div>
      <p class="muted">Hybrid fuses pgvector similarity and full-text ranks with Reciprocal Rank Fusion, in one SQL query.</p>
      <h3>Try asking</h3>
      <div class="chips">${SUGGESTED.map((s) => `<button class="chip" data-q="${esc(s)}">${esc(LABEL[s] ?? s)}</button>`).join("")}</div>
    </aside>
    <div class="main">
      <form id="askf"><input id="q" autocomplete="off" placeholder="Ask the team's docs a question…" aria-label="Question"><button>Search</button></form>
      <div class="log">${state.log.length ? state.log.map(entry).join("") : empty()}</div>
    </div>
    <aside class="doc">${docPanel()}</aside>
  </section>`;
}

function empty() {
  return `<div class="empty"><p>Every search below runs the server's own SQL against PostgreSQL with pgvector, running in this tab. Pick a client on the left to see permissions at work.</p></div>`;
}

function entry(e: (typeof state.log)[number]) {
  const call = { method: "tools/call", params: { name: "search_docs", arguments: { query: e.q, limit: 5 } } };
  const audit = { tool: "search_docs", client: e.client === "local" ? "local" : e.client, spaces: e.spaces, ms: +e.ms.toFixed(1), hits: e.hits.length, q: fnv1a(e.q).toString(16).padStart(8, "0") };
  return `
  <article class="turn">
    <div class="you">${esc(e.q)}</div>
    <details class="wire"><summary>MCP request and audit line</summary><pre>${esc(JSON.stringify(call, null, 2))}</pre><p class="muted">Logged on the server (the question is hashed, not stored):</p><pre>${esc(JSON.stringify(audit))}</pre></details>
    <div class="meta">${e.mode} · ${e.hits.length} results · ${e.ms.toFixed(1)} ms in PGlite · spaces: ${e.spaces.join(", ") || "none"}</div>
    ${e.note ? `<p class="note">${esc(e.note)}</p>` : ""}
    <ol class="hits">${e.hits
      .map(
        (h) => `<li>
        <button class="cite" data-space="${h.space}" data-path="${esc(h.path)}" data-from="${h.line_start}" data-to="${h.line_end}">${esc(h.citation)}</button>
        <span class="space on">${h.space}</span>
        ${h.matched_by.map((m) => `<span class="by ${m}">${m}</span>`).join("")}
        <span class="score">RRF ${h.score.toFixed(4)}</span>
        <div class="heading">${esc(h.title)} › ${esc(h.heading.split(" > ").slice(1).join(" › ") || h.title)}</div>
        <p class="snippet">${highlight(plain(h.text.split("\n\n").slice(1).join(" ")).slice(0, 260).replace(/[\s.]+$/, ""), e.q)}…</p>
      </li>`,
      )
      .join("")}</ol>
  </article>`;
}

function docPanel() {
  if (!state.open) return `<div class="docempty"><h3>read_document</h3><p class="muted">Click a citation to open the cited lines, as an assistant would with read_document.</p></div>`;
  const d = store.doc(state.open.space, state.open.path)!;
  const lines = d.source.split("\n");
  return `
    <h3>read_document <code>${esc(d.space)}/${esc(d.path)}</code></h3>
    <div class="src">${lines
      .map((l, i) => {
        const n = i + 1;
        const hot = n >= state.open!.from && n <= state.open!.to;
        return `<div class="ln${hot ? " hot" : ""}" ${hot && n === state.open!.from ? 'id="hot"' : ""}><span>${n}</span>${esc(l) || "&nbsp;"}</div>`;
      })
      .join("")}</div>`;
}

let evals: any = null;
function evalsView() {
  if (!evals) return `<section class="evals"><p>Loading…</p></section>`;
  const m = evals.modes;
  const row = (k: string) => `<tr><th>${k}</th>${["hit_at_1", "recall_at_5", "mrr_at_10"].map((x) => `<td>${m[k][x].toFixed(3)}</td>`).join("")}</tr>`;
  const missed = evals.per_question.filter((r: any) => r.hybrid.hit_at_1 === 0);
  return `<section class="evals">
    <h2>Retrieval evals, the gate CI runs on every change</h2>
    <p>${evals.questions} questions over the sample handbook, each with the document that answers it. Many use everyday words ("vacation") where the docs say something else ("annual leave"); some are exact identifiers (<code>next_cursor</code>), where keyword search earns its place.</p>
    <table><thead><tr><th>Retriever</th><th>hit@1</th><th>recall@5</th><th>MRR@10</th></tr></thead><tbody>${["vector", "keyword", "hybrid"].map(row).join("")}</tbody></table>
    <p class="muted">hit@1: the right document came first. recall@5: it was in the top five. MRR@10: how near the top it ranked, on average (1.0 is always first). On a handbook this small every retriever does well, and the built-in embedder's thesaurus gives vector search a small edge on hit@1; hybrid is the default because it also finds exact names, like a field or a flag, that meaning alone can miss.</p>
    <p class="gate ${evals.gate.passed ? "ok" : "bad"}">Gate: ${evals.gate.passed ? "passed" : "failed"}. Permission leaks: ${evals.leaks}.</p>
    <p class="muted">The build fails if hybrid recall@5 drops below 0.95, MRR@10 below 0.85 or hit@1 below 0.80, if any metric falls more than 0.03 against the committed baseline, or if a client limited to one space ever sees another space's document.</p>
    <h3>Where hybrid's top result was not the expected document</h3>
    <ul class="misses">${missed.map((r: any) => `<li><b>${esc(r.q)}</b><br><span class="muted">wanted ${r.expect.join(", ")}; got ${r.hybrid.top.join(", ")}</span></li>`).join("") || "<li>None.</li>"}</ul>
  </section>`;
}

function connectView() {
  return `<section class="connect">
    <h2>Connect an assistant</h2>
    <h3>Claude Code</h3>
    <pre>claude mcp add kitebase --env KITEBASE_DATABASE_URL=postgresql://localhost/kitebase -- kitebase serve</pre>
    <h3>Claude Desktop, Cursor and other clients (stdio)</h3>
    <pre>${esc(JSON.stringify({ mcpServers: { kitebase: { command: "kitebase", args: ["serve"], env: { KITEBASE_DATABASE_URL: "postgresql://localhost/kitebase", KITEBASE_TOKEN: "kb_…" } } } }, null, 2))}</pre>
    <h3>Over HTTP, for a team</h3>
    <pre>kitebase token support-assistant --spaces support,sales   # prints the token once
KITEBASE_ACCESS_FILE=access.yaml kitebase serve --transport streamable-http --public-url https://kb.example.com</pre>
    <p class="muted">Requests without a known bearer token get a 401. A token's spaces become its scopes, and every query filters on them in SQL.</p>
    <h3>Tools the server exposes</h3>
    <ul>
      <li><code>search_docs(query, spaces?, limit?)</code> hybrid search with citations</li>
      <li><code>read_document(path, space?, line_start?, line_end?)</code> the cited lines, numbered</li>
      <li><code>list_spaces()</code> and <code>whats_new(days?)</code></li>
      <li>Resource <code>kitebase://docs/{space}/{name}</code> and prompt <code>answer_with_citations</code></li>
    </ul>
    <p class="muted">All tools are marked read-only. The vectors in this demo come from Kitebase's built-in hashing embedder, so nothing needs an API key; point <code>KITEBASE_EMBEDDINGS_URL</code> at any OpenAI-compatible endpoint to use a neural model.</p>
  </section>`;
}

function render() {
  $("#app").innerHTML = `${header()}
    <div class="banner"><b>Kitebase lets AI assistants search a team's docs and cite the exact lines, and each assistant sees only the spaces it's allowed.</b> The docs are made up; search runs in your browser on PostgreSQL with pgvector, using the server's own schema and SQL.</div>
    ${state.tab === "ask" ? askView() : state.tab === "evals" ? evalsView() : connectView()}`;
  document.getElementById("hot")?.scrollIntoView({ block: "center" });
  bind();
}

function bind() {
  document.querySelectorAll<HTMLButtonElement>("[data-tab]").forEach((b) => (b.onclick = () => { state.tab = b.dataset.tab as any; render(); }));
  document.querySelectorAll<HTMLButtonElement>("[data-mode]").forEach((b) => (b.onclick = () => {
    state.mode = b.dataset.mode as Mode;
    const last = state.log[0];
    if (last) ask(last.q); else render();
  }));
  document.querySelectorAll<HTMLButtonElement>("[data-q]").forEach((b) => (b.onclick = () => ask(b.dataset.q!)));
  document.querySelectorAll<HTMLButtonElement>(".cite").forEach((b) => (b.onclick = () => {
    state.open = { space: b.dataset.space!, path: b.dataset.path!, from: +b.dataset.from!, to: +b.dataset.to! };
    render();
  }));
  const sel = document.getElementById("client") as HTMLSelectElement | null;
  if (sel) sel.onchange = () => {
    state.client = CLIENTS.find((c) => c.id === sel.value)!;
    const last = state.log[0];
    if (last) ask(last.q); else render();
  };
  const f = document.getElementById("askf") as HTMLFormElement | null;
  if (f) f.onsubmit = (ev) => { ev.preventDefault(); ask(($("#q") as HTMLInputElement).value); };
}

(async () => {
  const boot = $("#boot");
  store = await Store.open(BASE, (s) => (boot.textContent = s + "…"));
  evals = await (await fetch(`${BASE}evals.json`)).json().catch(() => null);
  render();
  // Start with a question answered, so the page shows what it does before anyone types.
  ask(new URLSearchParams(location.search).get("q") ?? SUGGESTED[0]!);
})().catch((e) => { $("#boot").textContent = `Couldn't start the demo: ${e}`; });
