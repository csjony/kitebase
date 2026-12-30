// A line-for-line port of src/kitebase/embed.py (HashingEmbedder), so the browser embeds a
// question exactly as the server does. src/embed.test.ts checks it against vectors that
// Python wrote.

export const DIM = 384;

const STOPWORDS = new Set(
  "a an and are as at be by can do does for from has have how i if in is it its my of on or our should so that the their there this to was we what when where which who why will with you your".split(" "),
);

const THESAURUS: Record<string, string> = {
  vacation: "leave", holiday: "leave", pto: "leave", timeoff: "leave", sick: "leave", ill: "leave", baby: "parental",
  outage: "incident", downtime: "incident", down: "incident", sev: "severity", pager: "oncall", paged: "oncall",
  rollback: "revert", undo: "revert", ship: "deploy", release: "deploy", prod: "production",
  money: "refund", reimburse: "expense", receipt: "expense", lunch: "expense", laptop: "equipment", computer: "equipment", answer: "response",
  discount: "discount", cheaper: "discount", price: "pricing", cost: "pricing", toggle: "flag",
  schema: "migration", column: "migration", angry: "escalation",
  complaint: "escalation", newhire: "onboarding", join: "onboarding", secret: "credential",
  password: "credential", key: "credential",
};

const SUFFIXES = ["ations", "ation", "ments", "ment", "ings", "ing", "ies", "ed", "es", "s"];
const enc = new TextEncoder();

export function fnv1a(s: string): number {
  let h = 0x811c9dc5;
  for (const b of enc.encode(s)) {
    h ^= b;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

export function stem(w: string): string {
  for (const suf of SUFFIXES) if (w.length > suf.length + 2 && w.endsWith(suf)) return w.slice(0, -suf.length);
  return w;
}

export function words(text: string): string[] {
  return (text.toLowerCase().match(/[a-z0-9]+/g) ?? []).filter((w) => !STOPWORDS.has(w));
}

const concept = (w: string): string | undefined => THESAURUS[w] ?? THESAURUS[stem(w)];

function features(text: string): [string, number][] {
  const raw = words(text);
  const toks = raw.map(stem);
  const out: [string, number][] = [];
  raw.forEach((w, i) => {
    const t = toks[i]!;
    out.push(["w:" + t, 1.0]);
    const known = concept(w);
    if (known) out.push(["w:" + stem(known), 0.9]);
    const padded = `#${t}#`;
    for (let j = 0; j < padded.length - 2; j++) out.push(["c:" + padded.slice(j, j + 3), 0.25]);
  });
  for (let i = 0; i + 1 < toks.length; i++) out.push(["b:" + toks[i] + "_" + toks[i + 1], 0.6]);
  return out;
}

export function embed(text: string): number[] {
  const v = new Array<number>(DIM).fill(0);
  for (const [f, w] of features(text)) {
    const h = fnv1a(f);
    v[h % DIM]! += (h & 0x80000000 ? -1 : 1) * w;
  }
  let norm = 0;
  for (const x of v) norm += x * x;
  norm = Math.sqrt(norm);
  return norm ? v.map((x) => x / norm) : v;
}

// The OR query search.py builds for full-text search, with the handbook's word for an everyday one.
export function tsquery(text: string): string {
  const ws = (text.toLowerCase().match(/[a-z0-9]+/g) ?? []).filter((w) => !STOPWORDS.has(w) && w.length > 1);
  return [...new Set([...ws, ...ws.map(concept).filter((c) => c !== undefined)])].join(" | ");
}
