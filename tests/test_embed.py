import json
import math
from pathlib import Path

import pytest

from kitebase.embed import HashingEmbedder, HttpEmbedder, fnv1a, stem

E = HashingEmbedder()
FIXTURE = Path(__file__).parent.parent / "site" / "src" / "embed.fixture.json"


def cos(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_fnv1a_known_values():
    # The same values are asserted by the TypeScript port's test.
    assert fnv1a("") == 0x811C9DC5
    assert fnv1a("a") == 0xE40C292C
    assert fnv1a("foobar") == 0xBF9CF968


def test_vectors_are_unit_length_and_deterministic():
    v = E.embed_one("How do I roll back a deploy?")
    assert len(v) == 384
    assert math.isclose(sum(x * x for x in v), 1.0, rel_tol=1e-9)
    assert v == E.embed_one("How do I roll back a deploy?")


def test_thesaurus_brings_everyday_words_close():
    q = E.embed_one("how many vacation days")
    leave = E.embed_one("Annual leave: everyone gets 25 days of leave a year")
    deploy = E.embed_one("Production deploys go out through the pipeline")
    assert cos(q, leave) > cos(q, deploy) + 0.1


def test_stemming():
    assert stem("deployments") == stem("deployment") == "deploy"
    assert stem("rolling") == "roll"


def test_matches_the_browser_port():
    # site/src/embed.fixture.json is written by the TypeScript test from the same inputs.
    if not FIXTURE.exists():
        return
    for case in json.loads(FIXTURE.read_text()):
        got = E.embed_one(case["text"])
        assert max(abs(a - b) for a, b in zip(got, case["vector"], strict=True)) < 1e-9


def test_http_embedder_checks_dimensions(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"data": [{"index": 0, "embedding": [0.1, 0.2]}]}).encode()

    import urllib.request

    seen = {}

    def fake(req, timeout):
        seen["auth"] = req.get_header("Authorization")
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    emb = HttpEmbedder("http://localhost:11434/v1", "nomic", dim=2, api_key="k")
    assert emb.embed(["x"]) == [[0.1, 0.2]]
    assert seen["auth"] == "Bearer k"
    bad = HttpEmbedder("http://localhost:11434/v1", "nomic", dim=3)
    try:
        bad.embed(["x"])
    except ValueError as e:
        assert "expected 3" in str(e)
    else:
        raise AssertionError("dimension mismatch not caught")


def test_http_embedder_sends_batches_and_waits_for_a_busy_endpoint(monkeypatch):
    import io
    import time
    import urllib.error
    import urllib.request

    calls, waits = [], []

    def fake(req, timeout):
        texts = json.loads(req.data)["input"]
        calls.append(len(texts))
        if len(calls) == 2:
            raise urllib.error.HTTPError(req.full_url, 429, "busy", {}, None)
        return io.BytesIO(
            json.dumps({"data": [{"index": i, "embedding": [1.0]} for i in range(len(texts))]}).encode()
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(time, "sleep", waits.append)
    assert len(HttpEmbedder("http://e", "m", dim=1).embed(["x"] * 100)) == 100
    assert calls == [64, 36, 36] and waits == [1.0]

    def refuse(req, timeout):
        calls.append(0)
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)

    calls.clear()
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(urllib.error.HTTPError):
        HttpEmbedder("http://e", "m", dim=1).embed(["x"])
    assert calls == [0]
