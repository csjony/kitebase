"""Text embeddings.

Kitebase ships a local, deterministic embedder so the whole project (server, tests, evals and
the in-browser demo) runs with no API key and no model download. It hashes stemmed words, word
pairs and character trigrams into a fixed-size vector, plus a small thesaurus that maps a few
everyday words onto the words the docs use ("vacation" -> "leave"). It is a stand-in for a
neural model, not a replacement: swap in `HttpEmbedder` for any OpenAI-compatible
`/embeddings` endpoint (OpenAI, Ollama, vLLM, LiteLLM) and re-ingest.

The hashing scheme is mirrored byte for byte in `site/src/embed.ts`, so the demo page embeds
queries in the browser and gets the same vectors as Python.
"""

from __future__ import annotations

import itertools
import json
import math
import re
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any, Protocol

DIM = 384

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "its",
        "my",
        "of",
        "on",
        "or",
        "our",
        "should",
        "so",
        "that",
        "the",
        "their",
        "there",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    ]
)

# Everyday words people type, mapped to the words the handbook uses. Each maps to a concept
# feature, so a question about "vacation" lands near a doc about "annual leave".
THESAURUS: dict[str, str] = {
    "vacation": "leave",
    "holiday": "leave",
    "pto": "leave",
    "timeoff": "leave",
    "sick": "leave",
    "ill": "leave",
    "baby": "parental",
    "outage": "incident",
    "downtime": "incident",
    "down": "incident",
    "sev": "severity",
    "pager": "oncall",
    "paged": "oncall",
    "rollback": "revert",
    "undo": "revert",
    "ship": "deploy",
    "release": "deploy",
    "prod": "production",
    "money": "refund",
    "reimburse": "expense",
    "receipt": "expense",
    "lunch": "expense",
    "laptop": "equipment",
    "computer": "equipment",
    "answer": "response",
    "discount": "discount",
    "cheaper": "discount",
    "price": "pricing",
    "cost": "pricing",
    "toggle": "flag",
    "schema": "migration",
    "column": "migration",
    "angry": "escalation",
    "complaint": "escalation",
    "newhire": "onboarding",
    "join": "onboarding",
    "secret": "credential",
    "password": "credential",
    "key": "credential",
}

BATCH = 64  # texts per request to an embeddings endpoint
ATTEMPTS = 4

_SUFFIXES = ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ed", "es", "s")


class Embedder(Protocol):
    dim: int
    name: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def fnv1a(data: str) -> int:
    """32-bit FNV-1a over UTF-8 bytes (identical in the TypeScript port)."""
    h = 0x811C9DC5
    for b in data.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def stem(word: str) -> str:
    for suf in _SUFFIXES:
        if len(word) > len(suf) + 2 and word.endswith(suf):
            return word[: -len(suf)]
    return word


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(w) for w in words if w not in STOPWORDS]


def concept(word: str) -> str | None:
    """The handbook's own word for an everyday one, if the thesaurus has it."""
    return THESAURUS.get(word) or THESAURUS.get(stem(word))


def features(text: str) -> list[tuple[str, float]]:
    raw = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS]
    toks = [stem(w) for w in raw]
    out: list[tuple[str, float]] = []
    for w, t in zip(raw, toks, strict=True):
        out.append(("w:" + t, 1.0))
        if known := concept(w):
            out.append(("w:" + stem(known), 0.9))
        padded = f"#{t}#"
        for i in range(len(padded) - 2):
            out.append(("c:" + padded[i : i + 3], 0.25))
    for a, b in itertools.pairwise(toks):
        out.append(("b:" + a + "_" + b, 0.6))
    return out


class HashingEmbedder:
    """Feature hashing into `dim` dimensions with a sign bit, L2-normalised."""

    name = "hashing-v2"

    def __init__(self, dim: int = DIM) -> None:
        self.dim = dim

    def embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for feat, weight in features(text):
            h = fnv1a(feat)
            sign = -1.0 if h & 0x80000000 else 1.0
            vec[h % self.dim] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm else vec

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


class HttpEmbedder:
    """Any OpenAI-compatible embeddings endpoint, e.g. OpenAI, Ollama or vLLM.

    The key is read by the caller (from an environment variable) and never logged.
    """

    def __init__(
        self, url: str, model: str, dim: int, api_key: str | None = None, timeout: float = 30
    ) -> None:
        self.url = url.rstrip("/") + "/embeddings"
        self.model = model
        self.dim = dim
        self.name = f"http:{model}"
        self._key = api_key
        self._timeout = timeout

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """In batches, since endpoints limit how much one request may hold."""
        return [v for part in itertools.batched(texts, BATCH) for v in self._request(part)]

    def _request(self, texts: Sequence[str]) -> list[list[float]]:
        body = json.dumps({"model": self.model, "input": list(texts)}).encode()
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        if self._key:
            req.add_header("Authorization", f"Bearer {self._key}")
        data = self._send(req)
        vecs = [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]
        for v in vecs:
            if len(v) != self.dim:
                raise ValueError(f"{self.model} returned {len(v)} dimensions, expected {self.dim}")
        return vecs

    def _send(self, req: urllib.request.Request) -> list[dict[str, Any]]:
        """Waits and tries again when the endpoint is busy; a refusal (a bad key, say) is final."""
        for attempt in itertools.count(1):
            try:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    return list(json.load(resp)["data"])
            except (urllib.error.URLError, TimeoutError) as e:
                status = getattr(e, "code", None)
                if attempt == ATTEMPTS or (status is not None and status != 429 and status < 500):
                    raise
                time.sleep(2.0**attempt / 2)
        raise AssertionError("unreachable")
