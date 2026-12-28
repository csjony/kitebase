// PostgreSQL with pgvector in the browser (PGlite), loaded with the same schema and hybrid SQL
// the server runs. corpus.json is written by scripts/export_demo.py from the Python code.

import { PGlite } from "@electric-sql/pglite";
import { vector } from "@electric-sql/pglite-pgvector";
import { embed, tsquery } from "./embed";

export type Mode = "hybrid" | "vector" | "keyword";

export interface Corpus {
  dim: number;
  embedder: string;
  rrf_k: number;
  schema: string;
  hybrid_sql: string;
  params: string[];
  documents: { space: string; path: string; title: string; source: string; chunks: Chunk[] }[];
}
interface Chunk { ordinal: number; heading: string; body: string; line_start: number; line_end: number; embedding: number[] }

export interface Hit {
  citation: string;
  space: string;
  path: string;
  title: string;
  heading: string;
  text: string;
  line_start: number;
  line_end: number;
  score: number;
  matched_by: string[];
}

export class Store {
  private constructor(private db: PGlite, readonly corpus: Corpus) {}

  static async open(base: string, onStep: (s: string) => void): Promise<Store> {
    onStep("Downloading the sample handbook");
    const corpus: Corpus = await (await fetch(`${base}corpus.json`)).json();
    onStep("Starting PostgreSQL with pgvector in your browser");
    const db = await PGlite.create({ extensions: { vector } });
    await db.exec("create extension if not exists vector;");
    await db.exec(corpus.schema);
    onStep(`Loading ${corpus.documents.length} documents`);
    for (const d of corpus.documents) {
      const r = await db.query<{ id: number }>(
        "insert into documents (space, path, title, sha256) values ($1, $2, $3, 'demo') returning id",
        [d.space, d.path, d.title],
      );
      for (const c of d.chunks) {
        await db.query(
          "insert into chunks (document_id, ordinal, heading, body, line_start, line_end, embedding) values ($1, $2, $3, $4, $5, $6, $7)",
          [r.rows[0]!.id, c.ordinal, c.heading, c.body, c.line_start, c.line_end, JSON.stringify(c.embedding)],
        );
      }
    }
    await db.exec("analyze");
    return new Store(db, corpus);
  }

  async search(query: string, spaces: string[], mode: Mode, limit = 5): Promise<{ hits: Hit[]; ms: number }> {
    if (!spaces.length || !query.trim()) return { hits: [], ms: 0 };
    const p: Record<string, unknown> = {
      vec: JSON.stringify(embed(query)), spaces, pool: 40, tsq: tsquery(query),
      use_vec: mode !== "keyword", use_kw: mode !== "vector", k: this.corpus.rrf_k, limit,
    };
    const t = performance.now();
    const res = await this.db.query<any>(this.corpus.hybrid_sql, this.corpus.params.map((n) => p[n]));
    const ms = performance.now() - t;
    const hits = res.rows.map((r) => ({
      citation: `${r.path}#L${r.line_start}-L${r.line_end}`, space: r.space, path: r.path, title: r.title,
      heading: r.heading, text: r.body, line_start: r.line_start, line_end: r.line_end,
      score: Math.round(r.score * 1e5) / 1e5, matched_by: r.srcs,
    }));
    return { hits, ms };
  }

  doc(space: string, path: string) {
    return this.corpus.documents.find((d) => d.space === space && d.path === path);
  }

  get spaces(): string[] {
    return [...new Set(this.corpus.documents.map((d) => d.space))].sort();
  }
}
