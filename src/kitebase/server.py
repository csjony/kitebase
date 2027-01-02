"""The MCP server: tools, a resource template and a prompt over the team's docs."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

import psycopg
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from .access import AccessPolicy
from .db import read_pool
from .embed import Embedder, HashingEmbedder
from .search import Mode, search

log = logging.getLogger("kitebase.audit")

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

INSTRUCTIONS = """Kitebase searches this team's internal docs (handbook, runbooks, policies).
Use search_docs first, then read_document for the full section when a snippet is not enough.
Quote the citation (path#Lstart-Lend) for every fact you use, and say when the docs don't
cover something rather than guessing. Results only include spaces this connection may read."""


MAX_QUERY = 1000  # characters; a question, not a document
MAX_LINES = 400


class Citation(BaseModel):
    citation: str = Field(description="path#Lstart-Lend, for quoting")
    space: str
    path: str
    title: str
    heading: str
    url: str | None
    score: float
    matched_by: list[str] = Field(description="Which retrievers found it: vector, keyword or both")
    text: str


class SearchResult(BaseModel):
    query: str
    spaces_searched: list[str]
    hits: list[Citation]
    note: str | None = None


class DocumentText(BaseModel):
    space: str
    path: str
    title: str
    url: str | None
    line_start: int
    line_end: int
    text: str = Field(description="The lines as they are in the file, each with its number")
    total_lines: int
    also_in: list[str] = Field(default=[], description="Other readable spaces with a document at this path")


class SpaceInfo(BaseModel):
    space: str
    documents: int
    chunks: int
    last_updated: str


class Change(BaseModel):
    space: str
    path: str
    title: str
    updated_at: str


@dataclass
class Settings:
    database_url: str
    policy: AccessPolicy = field(default_factory=lambda: AccessPolicy(None))
    embedder: Embedder = field(default_factory=HashingEmbedder)
    stdio_token: str | None = None
    mode: Mode = "hybrid"


def _audit(tool: str, client: str, spaces: list[str], started: float, **extra: Any) -> None:
    # The query itself is not logged, only a short hash, because questions can carry personal data.
    log.info(
        json.dumps(
            {
                "tool": tool,
                "client": client,
                "spaces": spaces,
                "ms": round((time.perf_counter() - started) * 1000, 1),
                **extra,
            }
        )
    )


def create_server(
    settings: Settings,
    **server_options: Any,
) -> MCPServer:
    """Build the server. `server_options` go to MCPServer, e.g. token_verifier and auth for HTTP."""

    def db() -> AbstractContextManager[psycopg.Connection[Any]]:
        return read_pool(settings.database_url).connection(timeout=10)

    def all_spaces(conn: psycopg.Connection[Any]) -> list[str]:
        return [r[0] for r in conn.execute("select distinct space from documents order by 1").fetchall()]

    def caller(conn: psycopg.Connection[Any]) -> tuple[str, list[str]]:
        """The caller's name and the spaces it may read."""
        token = get_access_token()
        if token is not None:
            return token.client_id, sorted(
                s.removeprefix("space:") for s in token.scopes if s.startswith("space:")
            )
        if settings.policy.open:
            return "local", all_spaces(conn)
        grant = settings.policy.check(settings.stdio_token)
        return (grant.name, sorted(grant.spaces)) if grant else ("anonymous", [])

    server = MCPServer(
        name="kitebase", title="Kitebase", version="0.1.0", instructions=INSTRUCTIONS, **server_options
    )

    @server.tool(title="Search the team's docs", annotations=READ_ONLY)
    def search_docs(query: str, spaces: list[str] | None = None, limit: int = 5) -> SearchResult:
        """Search the docs by meaning and by keyword. Returns the best sections with citations.

        Args:
            query: A question or keywords, in plain words.
            spaces: Optional subset of spaces to search, e.g. ["engineering"]. Defaults to all you can read.
            limit: How many sections to return (1 to 10).
        """
        started = time.perf_counter()
        limit = max(1, min(limit, 10))
        query = query[:MAX_QUERY]
        with db() as conn:
            client, allowed = caller(conn)
            wanted = [s for s in (spaces or allowed) if s in allowed]
            hits = search(conn, settings.embedder, query, wanted, limit=limit, mode=settings.mode)
        note = None
        if spaces and set(spaces) - set(allowed):
            note = "Some requested spaces are not readable with this connection and were skipped."
        if not hits:
            note = (note + " " if note else "") + "Nothing in the docs matched. Say so rather than guessing."
        _audit(
            "search_docs",
            client,
            wanted,
            started,
            hits=len(hits),
            q=hashlib.sha256(query.encode()).hexdigest()[:12],
        )
        return SearchResult(
            query=query,
            spaces_searched=wanted,
            note=note,
            hits=[
                Citation(**{k: v for k, v in h.as_dict().items() if k in Citation.model_fields}) for h in hits
            ],
        )

    @server.tool(title="Read a document", annotations=READ_ONLY)
    def read_document(
        path: str, space: str | None = None, line_start: int = 1, line_end: int | None = None
    ) -> DocumentText:
        """Read a document, or a line range of it, as cited by search_docs (path#Lstart-Lend).

        Args:
            path: The document path from a citation, e.g. "engineering/deploys.md".
            space: The space, if the same path exists in more than one.
            line_start: First line to return (1-based).
            line_end: Last line to return. At most 400 lines come back at once.
        """
        started = time.perf_counter()
        with db() as conn:
            client, allowed = caller(conn)
            rows = conn.execute(
                "select space, path, title, url, coalesce(source, '') from documents "
                "where path = %s and space = any(%s) and (%s::text is null or space = %s) order by space",
                (path, allowed, space, space),
            ).fetchall()
        _audit("read_document", client, allowed, started, found=bool(rows))
        if not rows:
            raise ToolError(f"No readable document at {path!r}. Use search_docs to find paths.")
        sp, p, title, url, source = rows[0]
        lines = source.splitlines()
        first = max(1, min(line_start, len(lines) or 1))
        last = min(line_end or len(lines), first + MAX_LINES - 1, len(lines))
        return DocumentText(
            space=sp,
            path=p,
            title=title,
            url=url,
            line_start=first,
            line_end=last,
            text="\n".join(f"{n}: {lines[n - 1]}" for n in range(first, last + 1)),
            total_lines=len(lines),
            also_in=[r[0] for r in rows[1:]],
        )

    @server.tool(title="List the spaces you can read", annotations=READ_ONLY)
    def list_spaces() -> list[SpaceInfo]:
        """List the doc spaces this connection can read, with sizes and when each last changed."""
        with db() as conn:
            _, allowed = caller(conn)
            rows = conn.execute(
                "select d.space, count(distinct d.id), count(c.id), max(d.updated_at) "
                "from documents d left join chunks c on c.document_id = d.id "
                "where d.space = any(%s) group by d.space order by d.space",
                (allowed,),
            ).fetchall()
        return [
            SpaceInfo(space=r[0], documents=r[1], chunks=r[2], last_updated=r[3].isoformat()) for r in rows
        ]

    @server.tool(title="What changed recently", annotations=READ_ONLY)
    def whats_new(days: int = 14) -> list[Change]:
        """Documents added or changed in the last `days` days, newest first."""
        with db() as conn:
            _, allowed = caller(conn)
            rows = conn.execute(
                "select space, path, title, updated_at from documents where space = any(%s) "
                "and updated_at > now() - make_interval(days => %s) order by updated_at desc limit 50",
                (allowed, max(1, min(days, 365))),
            ).fetchall()
        return [Change(space=r[0], path=r[1], title=r[2], updated_at=r[3].isoformat()) for r in rows]

    @server.resource(
        "kitebase://docs/{space}/{name}",
        name="document",
        mime_type="text/markdown",
        description="A document by space and file name (top-level files).",
    )
    def document_resource(space: str, name: str) -> str:
        started = time.perf_counter()
        with db() as conn:
            client, allowed = caller(conn)
            row = conn.execute(
                "select source from documents where path = %s and space = %s and space = any(%s)",
                (name, space, allowed),
            ).fetchone()
        _audit("document", client, allowed, started, found=bool(row))
        if not row:
            raise ValueError(f"No readable document at {space}/{name}.")
        return str(row[0])

    @server.prompt(title="Answer from the docs, with citations")
    def answer_with_citations(question: str) -> str:
        """Ask the assistant to answer only from the docs and cite every fact."""
        return (
            f"Answer this question using only the team's docs: {question}\n\n"
            "Call search_docs first. Cite each fact as (path#Lstart-Lend). If the docs don't cover "
            "it, say that plainly and suggest who might know."
        )

    return server


def settings_from_env() -> Settings:
    from .embed import HttpEmbedder

    url = os.environ.get("KITEBASE_DATABASE_URL", "postgresql://localhost:5432/kitebase")
    embedder: Embedder = HashingEmbedder()
    if os.environ.get("KITEBASE_EMBEDDINGS_URL"):
        embedder = HttpEmbedder(
            os.environ["KITEBASE_EMBEDDINGS_URL"],
            os.environ.get("KITEBASE_EMBEDDINGS_MODEL", "text-embedding-3-small"),
            int(os.environ.get("KITEBASE_EMBEDDINGS_DIM", "1536")),
            os.environ.get("KITEBASE_EMBEDDINGS_KEY"),
        )
    return Settings(
        database_url=url,
        policy=AccessPolicy.load(os.environ.get("KITEBASE_ACCESS_FILE")),
        embedder=embedder,
        stdio_token=os.environ.get("KITEBASE_TOKEN"),
    )


def configure_logging() -> None:
    # stdout carries the MCP protocol over stdio, so logs go to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
