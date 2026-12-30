import "./style.css";
import type { Hit, Mode, Store } from "./db";
import { words } from "./embed";
import setup from "./assistants.json";

const BASE = import.meta.env.BASE_URL;

interface Doc { space: string; path: string; title: string; source: string }
interface Audit { tool: string; client: string; spaces: string[]; ms: number; hits: number; q: string }
interface Answer { hits: Hit[]; note: string | null; audit: Audit }
interface Opening {
  documents: Doc[];
  recorded: Record<string, { answers: Record<string, Answer>; refused: Record<string, string> }>;
}
type Assistant = { id: string; name: string; note: string; spaces: string[] | null };

const ASSISTANTS = setup.assistants as Assistant[];
const QUESTIONS = setup.questions;
// How a question reads on its button, where the words alone wouldn't say why it's there.
const LABEL: Record<string, string> = { next_cursor: "An exact name: next_cursor" };
const SPACE: Record<string, string> = { engineering: "Engineering", people: "People", sales: "Sales", support: "Support" };
const MODES: { id: Mode; name: string }[] = [
  { id: "hybrid", name: "Meaning and exact words" },
  { id: "vector", name: "Meaning only" },
  { id: "keyword", name: "Exact words only" },
];
const BY: Record<string, string> = { vector: "meaning", keyword: "exact words" };
const STOP = new Set("the and get how who what for does can you are has have with from that this our now into much many any".split(" "));

let docs: Doc[] = [];
let recorded: Opening["recorded"] = {};
let evals: any = null;
let store: Promise<Store> | null = null;

const state = {
  who: ASSISTANTS[0]!,
  mode: "hybrid" as Mode,
  q: "",
  live: false,
  answer: null as Answer | null,
  best: null as Hit | null, // what someone who can read everything would get first
  open: null as { space: string; path: string; from: number; to: number } | null,
  refused: null as { doc: Doc; text: string } | null,
};

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
const spaces = () => [...new Set(docs.map((d) => d.space))];
const readable = (a: Assistant) => a.spaces ?? spaces();
const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const LOCK = `<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path d="M4.5 7V5a3.5 3.5 0 0 1 7 0v2" fill="none" stroke="currentColor" stroke-width="1.8"/><rect x="2.8" y="7" width="10.4" height="7.5" rx="1.6" fill="currentColor"/></svg>`;

function openStore(): Promise<Store> {
  store ??= import("./db").then((m) => m.Store.open(BASE));
  return store;
}

async function sha12(s: string) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 12);
}

const EVERYTHING = ASSISTANTS.find((a) => !a.spaces)!;
let turn = 0;

async function ask(q: string) {
  q = q.trim();
  if (!q) return $("q").focus();
  const mine = ++turn;
  state.q = q;
  state.refused = null;
  ($("q") as HTMLInputElement).value = q;
  const rec = state.mode === "hybrid" ? recorded[state.who.id]?.answers[q] : undefined;
  let answer: Answer, best: Hit | null;
  if (rec) {
    answer = rec;
    best = recorded[EVERYTHING.id]!.answers[q]!.hits[0] ?? null;
  } else {
    const wait = setTimeout(() => mine === turn && say("Starting the database in your browser. The first question of your own takes a moment."), 250);
    try {
      const db = await openStore();
      const got = await db.search(q, readable(state.who), state.mode, 5);
      best = state.who.spaces ? ((await db.search(q, spaces(), state.mode, 1)).hits[0] ?? null) : null;
      answer = {
        hits: got.hits,
        note: got.hits.length ? null : "Nothing in the docs matched. Say so rather than guessing.",
        audit: { tool: "search_docs", client: state.who.id, spaces: readable(state.who), ms: +got.ms.toFixed(1), hits: got.hits.length, q: await sha12(q) },
      };
    } catch (e) {
      console.warn(e);
      store = null;
      if (mine === turn) say("Your browser couldn't start the database, so only the questions above work here. Try another browser for your own.", true);
      return;
    } finally {
      clearTimeout(wait);
    }
  }
  if (mine !== turn) return; // a newer question is on its way
  state.live = !rec;
  state.answer = answer;
  state.best = best;
  const h = answer.hits[0];
  state.open = h ? { space: h.space, path: h.path, from: h.line_start, to: h.line_end } : null;
  draw();
}

function say(text: string, bad = false) {
  const el = $("aside");
  el.className = `aside${bad ? " bad" : ""}`;
  el.textContent = text;
}

// ---- who is asking, and the questions to try

function drawWho() {
  $("who").innerHTML = ASSISTANTS.map((a) => {
    const on = a.id === state.who.id;
    const pips = spaces().map((s) => `<i class="${s}${readable(a).includes(s) ? "" : " shut"}"></i>`).join("");
    return `<button role="radio" aria-checked="${on}" tabindex="${on ? 0 : -1}" data-who="${a.id}">
      <b>${a.name}</b><span class="reads">${a.spaces ? `Reads ${list(a.spaces.map((s) => SPACE[s]!))}` : "Reads every shelf"}</span><span class="pips" aria-hidden="true">${pips}</span></button>`;
  }).join("");
}

function drawTries() {
  $("tries").innerHTML = QUESTIONS.map((q) => `<button data-q="${esc(q)}" aria-pressed="${q === state.q}">${esc(LABEL[q] ?? q)}</button>`).join("");
}

// ---- the bookcase: drawn once, then books slide out and shelves close

function buildCase() {
  $("case").innerHTML = spaces()
    .map((s) => {
      const books = docs.filter((d) => d.space === s);
      return `<div class="bay ${s}" data-space="${s}" style="--n:${books.length}">
        <h2>${SPACE[s]}<span class="lock">${LOCK}<span class="locktext">Closed</span></span></h2>
        <div class="shelf">${books
          .map((d, i) => `<button class="book" data-doc="${esc(`${d.space}/${d.path}`)}" style="--h:${[96, 88, 100, 92, 86, 98, 90][i % 7]}%"><span class="t">${esc(d.title)}</span><span class="sr"></span><span class="rank"></span></button>`)
          .join("")}</div></div>`;
    })
    .join("");
}

const docId = (h: { space: string; path: string }) => `${h.space}/${h.path}`;
const ranked = () => [...new Set((state.answer?.hits ?? []).map(docId))]; // documents, best first

function drawCase() {
  const ok = readable(state.who);
  const order = ranked();
  document.querySelectorAll<HTMLElement>(".bay").forEach((b) => b.classList.toggle("shut", !ok.includes(b.dataset.space!)));
  document.querySelectorAll<HTMLElement>(".book").forEach((b) => {
    const id = b.dataset.doc!;
    const shut = !ok.includes(id.split("/")[0]!);
    const rank = order.indexOf(id);
    b.classList.toggle("out", rank >= 0);
    b.classList.toggle("first", rank === 0);
    b.classList.toggle("open", !!state.open && !state.refused && id === `${state.open.space}/${state.open.path}`);
    b.classList.toggle("tried", !!state.refused && id === `${state.refused.doc.space}/${state.refused.doc.path}`);
    b.querySelector(".rank")!.textContent = rank >= 0 ? String(rank + 1) : "";
    b.querySelector(".sr")!.textContent = shut ? ", on a closed shelf. Try to read it anyway" : rank >= 0 ? ", match" : "";
  });
}

// ---- what came back

const plain = (t: string) => t.replace(/\*\*(.+?)\*\*/g, "$1").replace(/`([^`]+)`/g, "$1").replace(/^- /gm, "");

function mark(text: string, q: string): string {
  const terms = new Set(words(q).filter((w) => w.length > 2 && !STOP.has(w)));
  if (/^\w+$/.test(q)) return esc(text).replaceAll(q, `<mark>${q}</mark>`);
  return esc(text).replace(/[A-Za-z0-9]+/g, (w) => (terms.has(w.toLowerCase()) ? `<mark>${w}</mark>` : w));
}

const section = (h: Hit) => h.heading.split(" > ").slice(1).join(" › ");

function drawHits() {
  const a = state.answer!, order = ranked();
  const cards = a.hits.map((h, i) => {
    const body = plain(h.text.split("\n\n").slice(1).join(" "));
    const cut = body.length > 170 ? `${body.slice(0, 170).replace(/\s+\S*$/, "")}…` : body;
    const on = !state.refused && state.open?.path === h.path && state.open.space === h.space && state.open.from === h.line_start;
    return `<li><button class="hit ${h.space}" data-hit="${i}" aria-pressed="${on}">
        <span class="n">${order.indexOf(docId(h)) + 1}</span>
        <span class="ti">${esc(h.title)}${section(h) ? ` <span class="sec">${esc(section(h))}</span>` : ""}</span>
        <span class="sn">${mark(cut, state.q)}</span>
        <span class="ci">${esc(h.path)}, ${lines(h.line_start, h.line_end)} <span class="by">found by ${list(h.matched_by.slice().reverse().map((m) => BY[m]!))}</span></span>
      </button></li>`;
  });
  $("hits").innerHTML = `<h2>What the ${state.who.spaces ? esc(state.who.name.replace(/^S|^E/, (c) => c.toLowerCase())) : "assistant on your laptop"} gets back</h2>
    ${a.hits.length ? `<ol>${cards.join("")}</ol>` : `<p class="none">Nothing matched. The assistant is told: “${esc(a.note ?? "")}”</p>`}`;
}

const lines = (a: number, b: number) => (a === b ? `line ${a}` : `lines ${a} to ${b}`);

function rich(t: string) {
  return mark(t, state.q)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

function drawPage() {
  const el = $("page");
  if (state.refused) {
    const { doc, text } = state.refused;
    el.className = `page no ${doc.space}`;
    el.innerHTML = `<div class="refusal">${LOCK}<h2>That shelf is closed</h2>
      <p>The ${esc(state.who.name.replace(/^S|^E/, (c) => c.toLowerCase()))} asked for <b>${esc(doc.title)}</b> by name. This is all it hears back:</p>
      <blockquote>${esc(text)}</blockquote>
      <p class="small">The server gives the same reply for a document that doesn't exist, so the assistant can't even tell that this one is there.</p>
      <button class="plain" data-back>Back to the answer</button></div>`;
    return;
  }
  if (!state.open) {
    el.className = "page empty";
    el.innerHTML = `<p>Take any book off an open shelf to read it.</p>`;
    return;
  }
  const o = state.open;
  const d = docs.find((x) => x.space === o.space && x.path === o.path)!;
  // Blocks of consecutive lines, so text flows but the line numbers stay those of the file.
  const src = d.source.split("\n");
  const blocks: { from: number; to: number; text: string; kind: string }[] = [];
  let inFront = false;
  src.forEach((l, i) => {
    const n = i + 1;
    if (l === "---" && (n === 1 || inFront)) { inFront = !inFront; return; }
    if (inFront || !l.trim()) return;
    const head = /^(#+) (.*)/.exec(l);
    const last = blocks.at(-1);
    if (head) blocks.push({ from: n, to: n, text: head[2]!, kind: head[1]!.length === 1 ? "h1" : "h2" });
    else if (l.startsWith("- ")) blocks.push({ from: n, to: n, text: l.slice(2), kind: "li" });
    else if (last && last.to === n - 1 && last.kind !== "h1" && last.kind !== "h2") { last.to = n; last.text += ` ${l.trim()}`; }
    else blocks.push({ from: n, to: n, text: l, kind: "p" });
  });
  el.className = `page ${o.space}`;
  el.innerHTML = `<div class="tab">${SPACE[o.space]}</div>
    ${blocks.map((b) => {
      const hot = b.from >= o.from && b.to <= o.to;
      const num = b.from === b.to ? `${b.from}` : `${b.from}–${b.to}`;
      const inner = b.kind === "h1" ? `<h2>${rich(b.text)}</h2>` : b.kind === "h2" ? `<h3>${rich(b.text)}</h3>` : `<p${b.kind === "li" ? ' class="li"' : ""}>${rich(b.text)}</p>`;
      return `<div class="blk${hot ? " hot" : ""}"><span class="ln" aria-hidden="true">${b.kind[0] === "h" ? "" : num}</span>${inner}</div>`;
    }).join("")}
    <p class="cite">${esc(o.space)}/${esc(o.path)}${o.to ? `, ${lines(o.from, o.to)} highlighted: the lines the assistant quotes` : ""}</p>`;
}

function drawAside() {
  const a = state.answer!, b = state.best;
  if (b && !readable(state.who).includes(b.space)) {
    const el = $("aside");
    el.className = "aside shut";
    el.innerHTML = `${LOCK}<span>The best answer is in <b>${esc(b.title)}</b> on the ${SPACE[b.space]} shelf, which is closed to this assistant. It never sees that book, only weaker matches from its own shelves.</span>
      <button data-doc="${esc(`${b.space}/${b.path}`)}">Try to read it anyway</button>`;
  } else {
    const n = new Set(a.hits.map((h) => `${h.space}/${h.path}`)).size;
    say(a.hits.length ? `${n === 1 ? "One document" : `${n} documents`} matched, best first. Click any book to read it${state.who.spaces ? ", or a closed one to see what the assistant would hear" : ""}.` : "Nothing matched on the open shelves.");
  }
}

function drawHow() {
  const a = state.answer!;
  const call = { method: "tools/call", params: { name: "search_docs", arguments: { query: state.q, limit: 5 } } };
  const wasOpen = ($("how").querySelector("details") as HTMLDetailsElement | null)?.open ?? false;
  $("how").innerHTML = `<div class="modes"><span id="modes-l">Search by</span><div role="radiogroup" aria-labelledby="modes-l">${MODES.map((m) => `<button role="radio" aria-checked="${m.id === state.mode}" tabindex="${m.id === state.mode ? 0 : -1}" data-mode="${m.id}">${m.name}</button>`).join("")}</div></div>
    <details${wasOpen ? " open" : ""}><summary>What went over the wire</summary>
      <div class="wire"><div><h3>The assistant sends</h3><pre tabindex="0">${esc(JSON.stringify(call, null, 2))}</pre></div>
      <div><h3>The server logs</h3><pre tabindex="0">${esc(JSON.stringify(a.audit, null, 1).replace(/\[\s+/g, "[").replace(/\s+\]/g, "]").replace(/",\s+"(?=[a-z]+"[\],])/g, '", "'))}</pre>
      <p>The question is logged only as a short fingerprint (<code>q</code>), because questions can carry personal details.</p></div></div>
      <p>${state.live
        ? `This search ran just now in your browser, on PostgreSQL with pgvector, using the server's own query. It took ${a.audit.ms} ms.`
        : "This answer was recorded from the real server when the page was built, so it shows at once. Type your own question and the search runs here, on PostgreSQL in your browser, with the same query."}</p>
    </details>`;
}

function draw() {
  drawWho(); drawTries(); drawCase(); drawAside(); drawHits(); drawPage(); drawHow();
  document.body.dataset.asked = `${state.who.id}|${state.mode}|${state.q}`;
}

// ---- scores and connecting

function drawScores() {
  const el = $("scores");
  if (!evals) { el.hidden = true; return; }
  const rows = evals.per_question as any[];
  const first = rows.filter((r) => r.hybrid.hit_at_1).length;
  const five = rows.filter((r) => r.hybrid.recall_at_5).length;
  const tests = rows.length * spaces().length;
  const m = evals.modes;
  const pct = (x: number) => `${(x * 100).toFixed(0)}%`;
  el.innerHTML = `<h2 id="scores-h">${first} of ${rows.length} test questions find the right document first${five === rows.length ? ", and all of them within the top five" : `, ${five} within the top five`}.</h2>
    <p>Every change to the code has to pass this test before it ships. Each square is one question; click it to ask it above.</p>
    <div class="dots">${rows.map((r, i) => `<button data-eval="${i}" class="${r.hybrid.hit_at_1 ? "" : "second"}" title="${esc(r.q)}" aria-label="Test ${i + 1}: ${esc(r.q)}${r.hybrid.hit_at_1 ? "" : " (right document not first)"}"></button>`).join("")}</div>
    <p class="key"><i></i> right document first <i class="second"></i> right document in the top five</p>
    <div class="two">
      <table><thead><tr><th scope="col">Searching by</th><th scope="col">First</th><th scope="col">Top five</th></tr></thead>
      <tbody>${MODES.map((x) => `<tr><th scope="row">${x.name}</th><td>${pct(m[x.id].hit_at_1)}</td><td>${pct(m[x.id].recall_at_5)}</td></tr>`).join("")}</tbody></table>
      <div class="leak"><strong>${evals.leaks}</strong><p>results from a closed shelf in ${tests} searches by assistants allowed only one. A single one would fail the build.</p></div>
    </div>
    <p class="small">With 16 documents all three do well, and exact words come out slightly ahead because an everyday word is also looked up as the handbook's own (“money back” finds “refund”). Both together is the default because each covers for the other on wording the list doesn't know.</p>`;
}

const CONNECT = [
  { h: "Claude Code", t: "claude mcp add kitebase --env KITEBASE_DATABASE_URL=postgresql://localhost/kitebase -- kitebase serve" },
  { h: "Claude Desktop, Cursor and others", t: JSON.stringify({ mcpServers: { kitebase: { command: "kitebase", args: ["serve"], env: { KITEBASE_DATABASE_URL: "postgresql://localhost/kitebase", KITEBASE_TOKEN: "kb_…" } } } }, null, 2) },
  { h: "One server for the whole team", t: "# prints a token once, with its line for the access file\nkitebase token support-assistant --spaces support,sales\n\nKITEBASE_ACCESS_FILE=access.yaml kitebase serve \\\n  --transport streamable-http --public-url https://kb.example.com" },
];

function drawConnect() {
  $("connect").innerHTML = `<h2 id="connect-h">Connect an assistant</h2>
    <p>Kitebase speaks MCP, the protocol that Claude, Cursor and other assistants use to reach outside tools. A token opens shelves; without a valid one, the server turns the request away.</p>
    <div class="ways">${CONNECT.map((c, i) => `<div class="way"><h3>${c.h}</h3><button class="copy" data-copy="${i}" aria-label="Copy the ${c.h} setup">Copy</button><pre tabindex="0">${esc(c.t)}</pre></div>`).join("")}</div>
    <p class="small">The assistant gets four read-only tools: search the docs, read a document, list its shelves, and see what changed lately. The search here uses a small built-in model of meaning, so it needs no API key; the server can use any OpenAI-compatible one instead.</p>`;
}

// ---- events

function tryDoc(id: string) {
  const doc = docs.find((d) => `${d.space}/${d.path}` === id)!;
  if (readable(state.who).includes(doc.space)) {
    const h = state.answer?.hits.find((x) => x.space === doc.space && x.path === doc.path);
    state.open = { space: doc.space, path: doc.path, from: h?.line_start ?? 0, to: h?.line_end ?? 0 };
    state.refused = null;
  } else {
    state.refused = { doc, text: recorded[state.who.id]!.refused[id]!.replace(/^Error executing tool \w+: /, "") };
  }
  drawCase(); drawHits(); drawPage(); reveal();
}

// On a phone the page sits above the list, so bring it into view after a tap.
function reveal() {
  const r = $("page").getBoundingClientRect();
  if (r.top < 0 || r.top > innerHeight - 160) $("page").scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function pick(id: string, focus = false) {
  state.who = ASSISTANTS.find((a) => a.id === id)!;
  void ask(state.q || QUESTIONS[0]!).then(() => focus && document.querySelector<HTMLElement>(`[data-who="${id}"]`)?.focus());
}

document.addEventListener("click", (ev) => {
  const b = (ev.target as HTMLElement).closest<HTMLButtonElement>("button");
  if (!b) return;
  const d = b.dataset;
  if (d.who) pick(d.who, true);
  else if (d.q) void ask(d.q).then(() => document.querySelector<HTMLElement>(`[data-q="${CSS.escape(d.q!)}"]`)?.focus({ preventScroll: true }));
  else if (d.doc) tryDoc(d.doc);
  else if (d.hit) {
    const h = state.answer!.hits[+d.hit]!;
    state.open = { space: h.space, path: h.path, from: h.line_start, to: h.line_end };
    state.refused = null;
    drawCase(); drawHits(); drawPage(); reveal();
    document.querySelector<HTMLElement>(`[data-hit="${d.hit}"]`)?.focus({ preventScroll: true });
  } else if ("back" in d) { state.refused = null; drawCase(); drawPage(); drawHits(); }
  else if (d.mode) { state.mode = d.mode as Mode; void ask(state.q).then(() => document.querySelector<HTMLElement>(`[data-mode="${d.mode}"]`)?.focus({ preventScroll: true })); }
  else if (d.eval) {
    state.who = EVERYTHING; state.mode = "hybrid";
    scrollTo({ top: 0, behavior: "auto" });
    void ask(evals.per_question[+d.eval].q);
  } else if (d.copy) {
    void navigator.clipboard.writeText(CONNECT[+d.copy]!.t).then(() => { b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy"), 1600); }, () => (b.textContent = "Select and copy"));
  }
});

// Arrow keys move within a radio group, as they do for native radio buttons.
document.addEventListener("keydown", (ev) => {
  const b = ev.target as HTMLElement;
  if (b.getAttribute?.("role") !== "radio") return;
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
  if (!step) return;
  ev.preventDefault();
  const all = [...b.parentElement!.querySelectorAll<HTMLElement>('[role="radio"]')];
  all[(all.indexOf(b) + step + all.length) % all.length]!.click();
});

$("ask").addEventListener("submit", (ev) => { ev.preventDefault(); void ask(($("q") as HTMLInputElement).value); });
$("q").addEventListener("focus", () => void openStore().catch(() => {}), { once: true }); // get ready while they type

(async () => {
  const get = async (f: string) => { const r = await fetch(`${BASE}${f}`); if (!r.ok) throw new Error(`${f}: ${r.status}`); return r.json(); };
  const [opening, scores] = await Promise.all([get("opening.json") as Promise<Opening>, get("evals.json").catch(() => null)]);
  docs = opening.documents;
  recorded = opening.recorded;
  // The server's answers name their lines only in the citation (path#L8-L10), as an assistant gets them.
  for (const r of Object.values(recorded)) for (const a of Object.values(r.answers)) for (const h of a.hits) {
    const m = /#L(\d+)-L(\d+)$/.exec(h.citation)!;
    h.line_start = +m[1]!;
    h.line_end = +m[2]!;
  }
  evals = scores;
  buildCase(); drawScores(); drawConnect();
  const p = new URLSearchParams(location.search);
  state.who = ASSISTANTS.find((a) => a.id === p.get("as")) ?? state.who;
  await ask(p.get("q") ?? QUESTIONS[0]!);
  if (!state.answer) { drawWho(); drawTries(); drawCase(); }
})().catch((e) => { console.error(e); say("The documents couldn't be loaded. Reload the page to try again.", true); });
