import random
import shutil

import pytest

from kitebase.db import connect, ingest_dir, migrate
from kitebase.embed import HashingEmbedder
from kitebase.search import search, tsquery

E = HashingEmbedder()


def test_hybrid_returns_citations(conn):
    hits = search(conn, E, "How do I undo a bad deploy?", ["engineering"], limit=5)
    assert hits
    assert {h.path for h in hits} & {"deploys.md", "migrations.md"}
    top = hits[0]
    assert top.citation.startswith(top.path + "#L")
    assert top.line_start <= top.line_end
    assert set(top.matched_by) <= {"vector", "keyword"}


def test_spaces_filter_is_enforced_in_sql(conn):
    hits = search(conn, E, "What is the refund policy for annual plans?", ["engineering", "people"], limit=10)
    assert all(h.space in ("engineering", "people") for h in hits)
    assert search(conn, E, "refund", [], limit=10) == []


def test_modes_differ(conn):
    kw = search(conn, E, "next_cursor", ["engineering"], mode="keyword")
    assert kw and kw[0].path == "api-style.md"
    assert all(h.matched_by == ["keyword"] for h in kw)
    vec = search(conn, E, "how many vacation days", ["people"], mode="vector")
    assert vec[0].path == "leave.md"


def test_tsquery_is_an_or_query_without_operators():
    assert (
        tsquery("Who approves a 15% discount? (sales) & more!") == "approves | 15 | discount | sales | more"
    )
    assert tsquery("a the of") == ""
    # An everyday word brings the handbook's own word along.
    assert tsquery("money back") == "money | back | refund"


def test_incremental_ingest(database_url, tmp_path):
    src = tmp_path / "docs"
    shutil.copytree("docs/sample/support", src)
    with connect(database_url) as conn:
        migrate(conn, E.dim, E.name)
        first = ingest_dir(conn, src, "scratch", E)
        assert first.added == 2 and first.chunks > 0
        again = ingest_dir(conn, src, "scratch", E)
        assert (again.added, again.updated, again.unchanged) == (0, 0, 2)
        (src / "refunds.md").write_text("# Refunds\n\nWe refund everything within 60 days.\n")
        (src / "escalation.md").unlink()
        changed = ingest_dir(conn, src, "scratch", E)
        assert (changed.updated, changed.removed) == (1, 1)
        hits = search(conn, E, "refund within 60 days", ["scratch"])
        assert hits[0].text.endswith("60 days.")
        conn.execute("delete from documents where space = 'scratch'")


def test_everyday_words_find_the_refund_policy(conn):
    hits = search(
        conn, E, "when can a customer get their money back", ["engineering", "people", "sales", "support"]
    )
    assert hits[0].path == "refunds.md"


def test_a_space_is_found_behind_closer_matches_elsewhere(database_url):
    """The vector index returns the nearest chunks of every space, and the closed ones are dropped
    after. 4,000 closer matches this client may not read must not leave it with nothing."""
    near = E.embed_one("Refund policy for annual plans: refunds within 30 days")
    far = E.embed_one("Deploy the release pipeline to production")
    rng = random.Random(1)
    rows = [
        (space, f"{i}.md", [x + rng.gauss(0, 0.02) for x in base])
        for space, n, base in (("crowd", 4000, near), ("quiet", 800, far))
        for i in range(n)
    ]
    with connect(database_url) as conn:
        migrate(conn, E.dim, E.name)
        try:
            with conn.transaction(), conn.cursor() as cur:
                cur.executemany(
                    "with d as (insert into documents (space, path, title, sha256) "
                    "values (%s, %s, 't', 'x') returning id) "
                    "insert into chunks "
                    "(document_id, ordinal, heading, embedding, body, line_start, line_end) "
                    "select id, 0, 'h', %s, 'x', 1, 1 from d",
                    rows,
                )
            conn.execute("analyze documents, chunks")
            hits = search(conn, E, "refund policy for annual plans", ["quiet"], limit=5, mode="vector")
            assert [h.space for h in hits] == ["quiet"] * 5
        finally:
            conn.execute("delete from documents where space in ('crowd', 'quiet')")


def test_a_mistyped_folder_does_not_empty_the_space(database_url, tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("# A\n\nStill here.\n")
    with connect(database_url) as conn:
        migrate(conn, E.dim, E.name)
        ingest_dir(conn, tmp_path / "docs", "scratch", E)
        with pytest.raises(FileNotFoundError):
            ingest_dir(conn, tmp_path / "dosc", "scratch", E)
        assert search(conn, E, "still here", ["scratch"])
        conn.execute("delete from documents where space = 'scratch'")
