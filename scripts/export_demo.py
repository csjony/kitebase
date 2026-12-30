"""Build the demo page's data from the real code: the sample docs chunked and embedded by the
Python embedder, the schema and hybrid SQL the server runs, and a fixture that keeps the
browser's embedder identical to Python's. With KITEBASE_DATABASE_URL set (after `kitebase eval`
has loaded the sample docs) it also asks the real MCP server the page's opening questions as each
assistant, so the page has something to show before its own database has started."""

import asyncio
import hashlib
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

from mcp.client.client import Client

from kitebase.access import AccessPolicy, Grant
from kitebase.chunk import chunk_markdown
from kitebase.db import SCHEMA
from kitebase.embed import DIM, HashingEmbedder
from kitebase.search import HYBRID_SQL, RRF_K
from kitebase.server import Settings, create_server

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


class Lines(logging.Handler):
    """Keeps the server's audit lines, so the page can show the real ones."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(json.loads(record.getMessage()))


async def ask_the_server(url: str, documents: list[dict[str, Any]]) -> dict[str, Any]:
    """Every opening question, as every assistant, and what each hears when it asks for a closed document."""
    setup = json.loads((SITE / "src" / "assistants.json").read_text())
    audit = Lines()
    log = logging.getLogger("kitebase.audit")
    log.addHandler(audit)
    log.setLevel(logging.INFO)
    out: dict[str, Any] = {}
    for a in setup["assistants"]:
        policy, token = AccessPolicy(None), None
        if a["spaces"] is not None:
            token = f"demo-{a['id']}"
            digest = hashlib.sha256(token.encode()).hexdigest()
            policy = AccessPolicy([Grant(a["id"], digest, tuple(a["spaces"]))])
        async with Client(create_server(Settings(database_url=url, policy=policy, stdio_token=token))) as c:
            answers = {}
            for q in setup["questions"]:
                res = await c.call_tool("search_docs", {"query": q, "limit": 5})
                answers[q] = {**(res.structured_content or {}), "audit": audit.lines[-1]}
            refused = {}
            for d in documents:
                if a["spaces"] is not None and d["space"] not in a["spaces"]:
                    denied = await c.call_tool("read_document", {"path": d["path"], "space": d["space"]})
                    if not denied.is_error:
                        raise SystemExit(f"{a['id']} could read {d['space']}/{d['path']}")
                    refused[f"{d['space']}/{d['path']}"] = denied.content[0].text
            out[a["id"]] = {"answers": answers, "refused": refused}
    return out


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
    url = os.environ.get("KITEBASE_DATABASE_URL")
    if url:
        opening = {
            "documents": [{k: d[k] for k in ("space", "path", "title", "source")} for d in docs],
            "recorded": asyncio.run(ask_the_server(url, docs)),
        }
        (SITE / "public" / "opening.json").write_text(json.dumps(opening))
    texts = ["How do I undo a bad release?", "vacation days", "SEV1 outage, bookings.waitlist & TLS 1.2", ""]
    fixture = [{"text": t, "vector": emb.embed_one(t)} for t in texts]
    (SITE / "src" / "embed.fixture.json").write_text(json.dumps(fixture))
    n = sum(len(d["chunks"]) for d in docs)
    print(f"{len(docs)} documents, {n} chunks", file=sys.stderr)


if __name__ == "__main__":
    main()
