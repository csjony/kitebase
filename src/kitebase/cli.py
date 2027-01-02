"""Command line: ingest docs, serve over MCP, run the evals, make access tokens."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .access import PolicyTokenVerifier, new_token
from .db import connect, ingest_dir, migrate, read_pool
from .server import configure_logging, create_server, settings_from_env


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kitebase", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    ing = sub.add_parser("ingest", help="Ingest a folder of Markdown into a space")
    ing.add_argument("folder", type=Path)
    ing.add_argument("--space", required=True)
    ing.add_argument("--base-url", help="Link prefix for citations, e.g. a wiki or repo URL")
    ing.add_argument("--no-prune", action="store_true", help="Keep documents whose files are gone")

    srv = sub.add_parser("serve", help="Run the MCP server")
    srv.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8765)
    srv.add_argument(
        "--public-url",
        default="http://127.0.0.1:8765",
        help="This server's public URL (the OAuth resource) when serving over HTTP",
    )

    ev = sub.add_parser("eval", help="Run the retrieval evals and check the gate")
    ev.add_argument("--questions", type=Path, default=Path("evals/questions.yaml"))
    ev.add_argument("--thresholds", type=Path, default=Path("evals/thresholds.yaml"))
    ev.add_argument("--baseline", type=Path, default=Path("evals/baseline.json"))
    ev.add_argument("--out", type=Path, default=Path("evals/report.json"))
    ev.add_argument("--markdown", type=Path, help="Also write a Markdown summary here")
    ev.add_argument("--update-baseline", action="store_true")

    tok = sub.add_parser("token", help="Create an access token for some spaces")
    tok.add_argument("name")
    tok.add_argument("--spaces", required=True, help="Comma-separated, e.g. support,sales")

    args = p.parse_args(argv)
    configure_logging()
    settings = settings_from_env()

    if args.cmd == "token":
        token, entry = new_token(args.name, [s.strip() for s in args.spaces.split(",") if s.strip()])
        print(f"Token (shown once, give it to the client): {token}\n\nAdd to your access file:\n{entry}")
        return 0

    if args.cmd == "ingest":
        with connect(settings.database_url) as conn:
            migrate(conn, settings.embedder.dim, settings.embedder.name)
            try:
                report = ingest_dir(
                    conn, args.folder, args.space, settings.embedder, args.base_url, not args.no_prune
                )
            except FileNotFoundError as e:
                print(e, file=sys.stderr)
                return 2
        print(json.dumps(report.__dict__), file=sys.stderr)
        return 0

    if args.cmd == "eval":
        from .evals import run_cli

        return run_cli(settings, args)

    if args.cmd == "serve":
        if args.transport == "stdio":
            create_server(settings).run("stdio")
            return 0
        import uvicorn
        from mcp.server.auth.settings import AuthSettings
        from starlette.requests import Request
        from starlette.responses import Response

        if settings.policy.open:
            print(
                "Refusing to serve over HTTP without KITEBASE_ACCESS_FILE: every space would be public.",
                file=sys.stderr,
            )
            return 2
        # Every request needs a bearer token from the access file; its spaces become its scopes.
        server = create_server(
            settings,
            token_verifier=PolicyTokenVerifier(settings.policy, resource=args.public_url),
            auth=AuthSettings(issuer_url=args.public_url, resource_server_url=args.public_url),
        )

        @server.custom_route("/healthz", methods=["GET"])  # type: ignore[untyped-decorator]
        async def healthz(_: Request) -> Response:
            """Up, and able to reach the database."""
            try:
                with read_pool(settings.database_url).connection(timeout=3) as conn:
                    conn.execute("select 1 from documents limit 1")
            except Exception:
                return Response("database unavailable", status_code=503)
            return Response("ok")

        uvicorn.run(server.streamable_http_app(host=args.host), host=args.host, port=args.port)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
