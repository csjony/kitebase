"""Who may read which spaces.

Tokens live in a YAML file as SHA-256 hashes, never in plain text:

    tokens:
      - name: support-assistant
        sha256: 9f2c...        # kitebase token create prints this
        spaces: [support, sales]

Over HTTP the token is the bearer token; over stdio it is the KITEBASE_TOKEN environment
variable. With no access file, the server is in local mode and every space is readable, which
suits one person running it on their own machine.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from pathlib import Path

import yaml
from mcp.server.auth.provider import AccessToken


@dataclass(frozen=True)
class Grant:
    name: str
    sha256: str
    spaces: tuple[str, ...]


class AccessPolicy:
    def __init__(self, grants: list[Grant] | None) -> None:
        # None means local mode (no file); an empty list means nobody gets in.
        self.grants = grants

    @property
    def open(self) -> bool:
        return self.grants is None

    @classmethod
    def load(cls, path: str | Path | None) -> AccessPolicy:
        if not path:
            return cls(None)
        data = yaml.safe_load(Path(path).read_text()) or {}
        grants = [
            Grant(name=t["name"], sha256=t["sha256"].lower(), spaces=tuple(t.get("spaces", [])))
            for t in data.get("tokens", [])
        ]
        return cls(grants)

    def check(self, token: str | None) -> Grant | None:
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
