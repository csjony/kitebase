"""Schema and storage on PostgreSQL with pgvector."""

from __future__ import annotations

import atexit
import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from .chunk import chunk_markdown
from .embed import Embedder

SCHEMA = """
create extension if not exists vector;

create table if not exists documents (
  id          bigserial primary key,
  space       text not null,
  path        text not null,
  title       text not null,
  url         text,
  sha256      text not null,
  updated_at  timestamptz not null default now(),
  unique (space, path)
);

-- The file as it was ingested, so a citation's lines can be read back exactly.
alter table documents add column if not exists source text;

create table if not exists chunks (
  id          bigserial primary key,
  document_id bigint not null references documents(id) on delete cascade,
  ordinal     int not null,
  heading     text not null,
  body        text not null,
  line_start  int not null,
  line_end    int not null,
  embedding   vector({dim}) not null,
  tsv         tsvector generated always as (to_tsvector('english', body)) stored
);

create index if not exists chunks_embedding_hnsw on chunks using hnsw (embedding vector_cosine_ops);
create index if not exists chunks_tsv_gin on chunks using gin (tsv);
create index if not exists chunks_document on chunks (document_id);

create table if not exists meta (key text primary key, value text not null);
"""


def connect(url: str) -> psycopg.Connection[Any]:
    """For ingesting: may create the extension and the tables, so it needs the rights to."""
    conn = psycopg.connect(url, autocommit=True)
    conn.execute("create extension if not exists vector")
    register_vector(conn)
    return conn


@cache
def read_pool(url: str) -> ConnectionPool[psycopg.Connection[Any]]:
    """For serving: a few connections shared by all calls, which PostgreSQL itself holds to reading."""
    pool: ConnectionPool[psycopg.Connection[Any]] = ConnectionPool(
        url,
        min_size=0,
        max_size=8,
        open=False,
        configure=register_vector,
        kwargs={
            "autocommit": True,
            "options": "-c default_transaction_read_only=on -c statement_timeout=10s",
        },
    )
    pool.open()
    atexit.register(pool.close)
    return pool


def migrate(conn: psycopg.Connection[Any], dim: int, embedder_name: str) -> None:
    version = conn.execute("select extversion from pg_extension where extname = 'vector'").fetchone()
    if version and tuple(int(x) for x in version[0].split(".")[:2]) < (0, 8):
        raise RuntimeError(f"Kitebase needs pgvector 0.8 or newer; this database has {version[0]}.")
    conn.execute(SCHEMA.replace("{dim}", str(dim)))
    row = conn.execute("select value from meta where key = 'embedder'").fetchone()
    if row and row[0] != embedder_name:
        raise RuntimeError(
            f"This database was built with the {row[0]} embedder, not {embedder_name}. "
            "Re-ingest into a fresh database to switch embedders."
        )
    conn.execute("insert into meta values ('embedder', %s) on conflict (key) do nothing", (embedder_name,))


@dataclass
class IngestReport:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    chunks: int = 0


@contextmanager
def transaction(conn: psycopg.Connection[Any]) -> Iterator[None]:
    with conn.transaction():
        yield


def ingest_dir(
    conn: psycopg.Connection[Any],
    root: Path,
    space: str,
    embedder: Embedder,
    base_url: str | None = None,
    prune: bool = True,
) -> IngestReport:
    """Ingest every Markdown file under `root` into `space`.

    Unchanged files (same SHA-256) are skipped, changed ones are re-chunked and re-embedded in
    one transaction, and files that disappeared are removed when `prune` is set.
    """
    report = IngestReport()
    seen: set[str] = set()
    files = sorted(root.rglob("*.md"))
    if not files:
        # With a mistyped folder, pruning would empty the whole space.
        raise FileNotFoundError(f"No Markdown files under {root}. Nothing was changed.")
    for file in files:
        rel = file.relative_to(root).as_posix()
        seen.add(rel)
        text = file.read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode()).hexdigest()
        row = conn.execute(
            "select id, sha256, source is not null from documents where space = %s and path = %s",
            (space, rel),
        ).fetchone()
        if row and row[1] == digest and row[2]:
            report.unchanged += 1
            continue
        parsed = chunk_markdown(text)
        vectors = embedder.embed([c.text for c in parsed.chunks]) if parsed.chunks else []
        url = parsed.meta.get("url") or (f"{base_url.rstrip('/')}/{rel}" if base_url else None)
        with transaction(conn):
            if row:
                doc_id = row[0]
                conn.execute(
                    "update documents set title = %s, url = %s, sha256 = %s, source = %s, updated_at = now() "
                    "where id = %s",
                    (parsed.title, url, digest, text, doc_id),
                )
                conn.execute("delete from chunks where document_id = %s", (doc_id,))
                report.updated += 1
            else:
                got = conn.execute(
                    "insert into documents (space, path, title, url, sha256, source) "
                    "values (%s, %s, %s, %s, %s, %s) returning id",
                    (space, rel, parsed.title, url, digest, text),
                ).fetchone()
                assert got is not None
                doc_id = got[0]
                report.added += 1
            with conn.cursor() as cur:
                cur.executemany(
                    "insert into chunks "
                    "(document_id, ordinal, heading, body, line_start, line_end, embedding) "
                    "values (%s, %s, %s, %s, %s, %s, %s)",
                    [
                        (doc_id, c.ordinal, c.heading, c.text, c.line_start, c.line_end, v)
                        for c, v in zip(parsed.chunks, vectors, strict=True)
                    ],
                )
            report.chunks += len(parsed.chunks)
    if prune:
        rows = conn.execute("select id, path from documents where space = %s", (space,)).fetchall()
        gone = [r[0] for r in rows if r[1] not in seen]
        if gone:
            conn.execute("delete from documents where id = any(%s)", (gone,))
            report.removed = len(gone)
    return report
