import os
from pathlib import Path

import psycopg
import pytest

from kitebase.db import connect, ingest_dir, migrate
from kitebase.embed import HashingEmbedder

SAMPLE = Path(__file__).parent.parent / "docs" / "sample"
SPACES = ["engineering", "people", "sales", "support"]


def _admin_url() -> str | None:
    return os.environ.get("KITEBASE_TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def database_url():
    url = _admin_url()
    if not url:
        pytest.skip("Set KITEBASE_TEST_DATABASE_URL to a PostgreSQL with pgvector to run database tests")
    with psycopg.connect(url, autocommit=True) as c:
        name = c.execute("select current_database()").fetchone()[0]
        if "test" not in name:
            pytest.exit(f"Refusing to wipe database {name!r}: the test database's name must contain 'test'")
        c.execute("drop schema if exists public cascade")
        c.execute("create schema public")
    return url


@pytest.fixture(scope="session")
def loaded(database_url):
    emb = HashingEmbedder()
    with connect(database_url) as conn:
        migrate(conn, emb.dim, emb.name)
        for space in SPACES:
            ingest_dir(conn, SAMPLE / space, space, emb)
    return database_url


@pytest.fixture
def conn(loaded):
    c = connect(loaded)
    yield c
    c.close()
