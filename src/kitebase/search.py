"""Hybrid retrieval: pgvector similarity and PostgreSQL full-text search, fused in one query."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Literal

import psycopg

from .embed import STOPWORDS, Embedder, concept

Mode = Literal["hybrid", "vector", "keyword"]

# Reciprocal Rank Fusion: each list contributes 1 / (K + rank). K = 60 is the usual choice; it
# keeps one list's top hit from drowning out a chunk that both lists rank well.
RRF_K = 60

HYBRID_SQL = """
with vec as (
  select c.id, row_number() over (order by c.embedding <=> %(vec)s::vector) as r
  from chunks c join documents d on d.id = c.document_id
  where d.space = any(%(spaces)s::text[])
  order by c.embedding <=> %(vec)s::vector
  limit %(pool)s::int
),
kw as (
  select c.id, row_number() over (order by ts_rank_cd(c.tsv, q) desc, c.id) as r
  from chunks c join documents d on d.id = c.document_id, to_tsquery('english', %(tsq)s::text) q
  where d.space = any(%(spaces)s::text[]) and %(tsq)s::text <> '' and c.tsv @@ q
  order by ts_rank_cd(c.tsv, q) desc, c.id
  limit %(pool)s::int
),
ranked as (
  select id, r, 'vector' as src from vec where %(use_vec)s::boolean
  union all
  select id, r, 'keyword' from kw where %(use_kw)s::boolean
),
fused as (
  select id, sum(1.0 / (%(k)s::int + r)) as score, array_agg(src order by src) as srcs
  from ranked group by id
)
select d.space, d.path, d.title, d.url, c.heading, c.body, c.line_start, c.line_end,
       f.score::float8, f.srcs
from fused f join chunks c on c.id = f.id join documents d on d.id = c.document_id
order by f.score desc, c.id
limit %(limit)s::int
"""


@dataclass
class Hit:
    space: str
    path: str
    title: str
    heading: str
    text: str
    line_start: int
    line_end: int
    score: float
    matched_by: list[str]
    url: str | None = None

    @property
    def citation(self) -> str:
        return f"{self.path}#L{self.line_start}-L{self.line_end}"

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "citation": self.citation}


def tsquery(text: str) -> str:
    """An OR query over the question's words, so ranking rewards chunks matching more of them.

    An everyday word also brings the handbook's word for it: "money back" looks for "refund" too.
    """
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS and len(w) > 1]
    words += [known for w in words if (known := concept(w))]
    return " | ".join(dict.fromkeys(words))


def search(
    conn: psycopg.Connection[Any],
    embedder: Embedder,
    query: str,
    spaces: list[str],
    limit: int = 5,
    mode: Mode = "hybrid",
    pool: int = 40,
) -> list[Hit]:
    if not spaces or not query.strip():
        return []
    vec = embedder.embed([query])[0]
    params = {
        "vec": _vector(vec),
        "tsq": tsquery(query),
        "spaces": spaces,
        "pool": pool,
        "k": RRF_K,
        "limit": limit,
        "use_vec": mode in ("hybrid", "vector"),
        "use_kw": mode in ("hybrid", "keyword"),
    }
    with conn.transaction():
        conn.execute("set local hnsw.ef_search = 100")
        # The index knows nothing of spaces: it finds the nearest chunks, and the filter then drops
        # the closed ones. Without this, a client with one small space gets what is left of the first
        # 100, often nothing. With it, the scan goes on, in order, until enough readable ones are found.
        # (On by default in some pgvector versions and off in others, so it is always said.)
        conn.execute("set local hnsw.iterative_scan = strict_order")
        conn.execute("set local hnsw.max_scan_tuples = 200000")
        rows = conn.execute(HYBRID_SQL, params).fetchall()
    return [
        Hit(
            space=r[0],
            path=r[1],
            title=r[2],
            url=r[3],
            heading=r[4],
            text=r[5],
            line_start=r[6],
            line_end=r[7],
            score=round(r[8], 5),
            matched_by=list(r[9]),
        )
        for r in rows
    ]


def _vector(v: list[float]) -> Any:
    from pgvector import Vector

    return Vector(v)
