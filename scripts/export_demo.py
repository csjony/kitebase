"""Build the demo page's data from the real code: the sample docs chunked and embedded by the
Python embedder, the schema and hybrid SQL the server runs, and a fixture that keeps the
browser's embedder identical to Python's."""

import json
import re
import sys
from pathlib import Path

from kitebase.chunk import chunk_markdown
from kitebase.db import SCHEMA
from kitebase.embed import DIM, HashingEmbedder
from kitebase.search import HYBRID_SQL, RRF_K

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def positional(sql: str) -> tuple[str, list[str]]:
    names: list[str] = []

    def sub(m: re.Match[str]) -> str:
        name = m.group(1)
        if name not in names:
            names.append(name)
        return f"${names.index(name) + 1}"

    return re.sub(r"%\((\w+)\)s", sub, sql), names


def main() -> None:
    emb = HashingEmbedder()
    sample = ROOT / "docs" / "sample"
    docs = []
    for space_dir in sorted(p for p in sample.iterdir() if p.is_dir()):
        for f in sorted(space_dir.rglob("*.md")):
            text = f.read_text()
            parsed = chunk_markdown(text)
            vecs = emb.embed([c.text for c in parsed.chunks])
            docs.append(
                {
                    "space": space_dir.name,
                    "path": f.relative_to(space_dir).as_posix(),
                    "title": parsed.title,
                    "source": text,
                    "chunks": [
                        {
                            "ordinal": c.ordinal,
                            "heading": c.heading,
                            "body": c.text,
                            "line_start": c.line_start,
                            "line_end": c.line_end,
                            "embedding": [round(x, 6) for x in v],
                        }
                        for c, v in zip(parsed.chunks, vecs, strict=True)
                    ],
                }
            )
    sql, order = positional(HYBRID_SQL)
    out = {
        "dim": DIM,
        "embedder": emb.name,
        "rrf_k": RRF_K,
        "schema": SCHEMA.replace("{dim}", str(DIM)).replace("create extension if not exists vector;", ""),
        "hybrid_sql": sql,
        "params": order,
        "documents": docs,
    }
    (SITE / "public").mkdir(parents=True, exist_ok=True)
    (SITE / "public" / "corpus.json").write_text(json.dumps(out))
    report = ROOT / "evals" / "report.json"
    if report.exists():
        (SITE / "public" / "evals.json").write_text(report.read_text())
    texts = ["How do I undo a bad release?", "vacation days", "SEV1 outage, bookings.waitlist & TLS 1.2", ""]
    fixture = [{"text": t, "vector": emb.embed_one(t)} for t in texts]
    (SITE / "src" / "embed.fixture.json").write_text(json.dumps(fixture))
    n = sum(len(d["chunks"]) for d in docs)
    print(f"{len(docs)} documents, {n} chunks", file=sys.stderr)


if __name__ == "__main__":
    main()
