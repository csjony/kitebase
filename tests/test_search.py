import shutil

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
