"""Who may read which spaces.

Tokens live in a YAML file as SHA-256 hashes, never in plain text:

    tokens:
      - name: support-assistant
        sha256: 9f2c...        # printed by: kitebase token support-assistant --spaces support,sales
        spaces: [support, sales]

Over HTTP the token is the bearer token; over stdio it is the KITEBASE_TOKEN environment
variable. With no access file, the server is in local mode and every space is readable, which
suits one person running it on their own machine.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path

import yaml
from mcp.server.auth.provider import AccessToken

log = logging.getLogger("kitebase")


@dataclass(frozen=True)
class Grant:
    name: str
    sha256: str
    spaces: tuple[str, ...]


class AccessPolicy:
    """The grants, read again when the file changes, so a token taken out stops working at once."""

    def __init__(self, grants: list[Grant] | None, path: Path | None = None) -> None:
        # None means local mode (no file); an empty list means nobody gets in.
        self.grants = grants
        self._path = path
        self._stamp = self._mtime()

    def _mtime(self) -> int | None:
        try:
            return self._path.stat().st_mtime_ns if self._path else None
        except OSError:
            return None

    def _refresh(self) -> None:
        stamp = self._mtime()
        if self._path is None or stamp == self._stamp:
            return
        try:
            self.grants = self._read(self._path)
        except Exception as e:
            # A file that is gone or half-written must not open anything, nor keep old tokens alive.
            log.error("the access file can't be read, so every token is refused: %s", type(e).__name__)
            self.grants = []
        self._stamp = stamp

    @property
    def open(self) -> bool:
        return self.grants is None

    @classmethod
    def load(cls, path: str | Path | None) -> AccessPolicy:
        if not path:
            return cls(None)
        return cls(cls._read(Path(path)), Path(path))

    @staticmethod
    def _read(path: Path) -> list[Grant]:
        data = yaml.safe_load(path.read_text()) or {}
        return [
            Grant(name=t["name"], sha256=t["sha256"].lower(), spaces=tuple(t.get("spaces") or []))
            for t in data.get("tokens") or []
        ]

    def check(self, token: str | None) -> Grant | None:
        self._refresh()
        if self.grants is None or not token:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        for g in self.grants:
            if hmac.compare_digest(g.sha256, digest):
                return g
        return None


class PolicyTokenVerifier:
    """MCP TokenVerifier for the HTTP transport: a token's spaces become its scopes."""

    def __init__(self, policy: AccessPolicy, resource: str | None = None) -> None:
        self.policy = policy
        self.resource = resource

    async def verify_token(self, token: str) -> AccessToken | None:
        grant = self.policy.check(token)
        if not grant:
            return None
        return AccessToken(
            token=token,
            client_id=grant.name,
            scopes=[f"space:{s}" for s in grant.spaces],
            resource=self.resource,
        )


def new_token(name: str, spaces: list[str]) -> tuple[str, str]:
    """Returns (token, YAML entry). Show the token once; store only the entry."""
    token = "kb_" + secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    entry = yaml.safe_dump({"tokens": [{"name": name, "sha256": digest, "spaces": spaces}]}, sort_keys=False)
    return token, entry
