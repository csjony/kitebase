import os

import psycopg
import pytest
from mcp.client.client import Client

from kitebase.access import AccessPolicy, Grant, PolicyTokenVerifier, new_token
from kitebase.db import read_pool
from kitebase.server import Settings, create_server

from .conftest import SAMPLE


def server_for(url, policy=None, token=None):
    return create_server(Settings(database_url=url, policy=policy or AccessPolicy(None), stdio_token=token))


async def test_tools_are_read_only_and_described(loaded):
    async with Client(server_for(loaded)) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert set(tools) == {"search_docs", "read_document", "list_spaces", "whats_new"}
    for t in tools.values():
        assert t.annotations.read_only_hint is True
        assert t.description
    assert "query" in tools["search_docs"].input_schema["properties"]


async def test_search_then_read(loaded):
    async with Client(server_for(loaded)) as c:
        res = await c.call_tool("search_docs", {"query": "How fast must I acknowledge a page at night?"})
        hits = res.structured_content["hits"]
        assert hits[0]["path"] == "oncall.md"
        cite = hits[0]["citation"]
        path, lines = cite.split("#")
        start, end = (int(x.lstrip("L")) for x in lines.split("-"))
        doc = await c.call_tool("read_document", {"path": path, "line_start": start, "line_end": end})
        # The file's own lines, each with its number, and no others.
        file = (SAMPLE / "engineering" / path).read_text().splitlines()
        assert doc.structured_content["text"] == "\n".join(
            f"{n}: {file[n - 1]}" for n in range(start, end + 1)
        )
        assert "15 minutes at night" in doc.structured_content["text"]
        whole = await c.call_tool("read_document", {"path": path})
        assert whole.structured_content["line_end"] == whole.structured_content["total_lines"] == len(file)


async def test_local_mode_lists_every_space(loaded):
    async with Client(server_for(loaded)) as c:
        res = await c.call_tool("list_spaces", {})
    spaces = [s["space"] for s in res.structured_content["result"]]
    assert spaces == ["engineering", "people", "sales", "support"]


async def test_a_token_only_reaches_its_spaces(loaded):
    token, _ = new_token("support-bot", ["support"])
    import hashlib

    policy = AccessPolicy([Grant("support-bot", hashlib.sha256(token.encode()).hexdigest(), ("support",))])
    async with Client(server_for(loaded, policy, token)) as c:
        res = await c.call_tool(
            "search_docs", {"query": "deploy to production", "spaces": ["engineering", "support"]}
        )
        assert all(h["space"] == "support" for h in res.structured_content["hits"])
        assert "not readable" in res.structured_content["note"]
        denied = await c.call_tool("read_document", {"path": "deploys.md"})
        assert denied.is_error
        # Worded the same for a closed document and one that doesn't exist, so it gives nothing away.
        missing = await c.call_tool("read_document", {"path": "nothing-here.md"})
        text = denied.content[0].text
        assert "No readable document at 'deploys.md'" in text
        assert missing.content[0].text == text.replace("deploys.md", "nothing-here.md")


async def test_wrong_token_reads_nothing(loaded):
    policy = AccessPolicy([Grant("x", "0" * 64, ("support",))])
    async with Client(server_for(loaded, policy, "kb_wrong")) as c:
        res = await c.call_tool("search_docs", {"query": "refund"})
    assert res.structured_content["hits"] == []
    assert res.structured_content["spaces_searched"] == []


async def test_prompt_and_resource(loaded):
    async with Client(server_for(loaded)) as c:
        prompt = await c.get_prompt("answer_with_citations", {"question": "What is our refund policy?"})
        assert "search_docs" in prompt.messages[0].content.text
        res = await c.read_resource("kitebase://docs/support/refunds.md")
        assert "30 days" in res.contents[0].text


@pytest.mark.parametrize("token,ok", [("good", True), ("bad", False)])
async def test_http_token_verifier_maps_spaces_to_scopes(token, ok):
    import hashlib

    policy = AccessPolicy([Grant("ci", hashlib.sha256(b"good").hexdigest(), ("engineering", "people"))])
    got = await PolicyTokenVerifier(policy, resource="https://kb.example").verify_token(token)
    if ok:
        assert got.client_id == "ci" and got.scopes == ["space:engineering", "space:people"]
    else:
        assert got is None


def test_serving_cannot_write(loaded):
    with read_pool(loaded).connection() as conn, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("delete from documents")


def test_a_token_taken_out_of_the_file_stops_working(tmp_path, caplog):
    path = tmp_path / "access.yaml"
    token, entry = new_token("bot", ["support"])
    path.write_text(entry)
    policy = AccessPolicy.load(path)
    assert policy.check(token).name == "bot"

    def rewrite(text, n):
        path.write_text(text)
        os.utime(path, ns=(n, n))

    rewrite("tokens: []", 1)
    assert policy.check(token) is None
    rewrite(entry, 2)
    assert policy.check(token).spaces == ("support",)
    # Broken or gone: nobody gets in, and it does not turn into open local mode.
    rewrite("tokens: [{", 3)
    assert policy.check(token) is None and not policy.open
    path.unlink()
    assert policy.check(token) is None and not policy.open
    assert "every token is refused" in caplog.text
