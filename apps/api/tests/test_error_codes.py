"""Every published error code (docs/reference/errors.md) as a client gets it: over HTTP next to
the unchanged `detail`, over MCP as a second text block after the unchanged message."""

import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from mcp import Client
from test_api import (  # noqa: F401 (fixtures)
    LAPTOP_KEY,
    WEB_KEY,
    _bearer,
    _grant,
    fake_memory,
    keyed_env,
    notes_env,
)
from test_query import FakeRag
from test_rbac_workspaces import LAPTOP, _call, keyed_ws  # noqa: F401 (fixture)

from enigram.adapters.driven import lightrag_engine
from enigram.adapters.driving import http_api
from enigram.adapters.driving.mcp_server import AppContext, create_server
from enigram.domain.errors import EnigramError, ProviderUnavailableError

DOC = Path(__file__).parents[3] / "docs/reference/errors.md"


def _http(response, status, code):
    body = response.json()
    assert (response.status_code, body["code"]) == (status, code)
    assert set(body) == {"detail", "code", "fix"}
    return body


def _mcp_error(result, code):
    assert result["isError"] and "structuredContent" not in result
    message, extra = (block["text"] for block in result["content"])
    data = json.loads(extra)
    assert data["code"] == code and set(data) == {"code", "fix"}
    return message, data["fix"]


def test_workspace_not_found(keyed_ws):  # noqa: F811
    client, _, _ = keyed_ws
    body = _http(
        client.get("/documents", headers={**LAPTOP, "X-Enigram-Workspace": "nope"}),
        404,
        "workspace_not_found",
    )
    assert body["detail"] == "No workspace 'nope'" and body["fix"]
    message, fix = _mcp_error(
        _call(client, "list_documents", {"workspace": "nope"}), "workspace_not_found"
    )
    assert message.endswith(": 404: No workspace 'nope'") and "list_workspaces" in fix


def test_role_too_low(keyed_ws):  # noqa: F811
    client, _, _ = keyed_ws
    body = _http(
        client.post(
            "/repos",
            json={"url": "https://github.com/org/h"},
            headers={**LAPTOP, "X-Enigram-Workspace": "ws-a"},
        ),
        403,
        "role_too_low",
    )
    assert body["detail"] == "Needs the maintainer role in workspace ws-a (yours: viewer)"
    message, _ = _mcp_error(
        _call(client, "add_memory", {"text": "x", "workspace": "ws-a"}), "role_too_low"
    )
    assert message.endswith("403: needs the contributor role in workspace ws-a (yours: viewer)")


def test_budget_exceeded(notes_env):  # noqa: F811
    client, store, *_ = notes_env
    _grant(store, "web", "admin")
    store.tokens.append(("job:index_repo", None, 10**9))
    ask = {"question": "Who?"}
    asked = client.post("/query", json=ask, headers=_bearer(WEB_KEY))
    queued = client.post(
        "/repos", json={"url": "https://github.com/org/h"}, headers=_bearer(WEB_KEY)
    )
    for response in (asked, queued):
        assert "Daily token budget" in _http(response, 429, "budget_exceeded")["detail"]
    message, _ = _mcp_error(_call(client, "query_knowledge_base", ask), "budget_exceeded")
    assert ": 429: Daily token budget" in message


def test_repo_not_indexed(notes_env):  # noqa: F811
    client, *_ = notes_env
    ask = {"question": "Who?", "scope": "code", "repo": "https://github.com/org/nope"}
    body = _http(
        client.post("/query", json=ask, headers=_bearer(LAPTOP_KEY)), 502, "repo_not_indexed"
    )
    assert "is not indexed; indexed: " in body["detail"]
    for tool, args in (
        ("query_knowledge_base", ask),
        ("get_annotations", {"symbol": "x", "repo": ask["repo"]}),
    ):
        _mcp_error(_call(client, tool, args), "repo_not_indexed")


def test_invalid_argument(notes_env):  # noqa: F811
    client, *_ = notes_env
    asked = client.get("/repos/1/query", params={"depth": 7}, headers=_bearer(WEB_KEY))
    body = _http(asked, 422, "invalid_argument")
    assert body["detail"] == "depth must be 1 to 6, not 7" and body["fix"]
    _mcp_error(_call(client, "query_graph", {"note": "orphaned"}), "invalid_argument")


def test_not_found_and_not_allowed(notes_env):  # noqa: F811
    client, store, *_ = notes_env
    _http(client.patch("/terms/99", json={"name": "x"}, headers=_bearer(WEB_KEY)), 404, "not_found")
    _mcp_error(_call(client, "get_annotations", {"symbol": "Nope"}), "not_found")

    _grant(store, "laptop-a", "contributor")
    own = client.post("/chat/sessions", json={}, headers=_bearer(WEB_KEY)).json()["id"]
    client.patch(f"/chat/sessions/{own}", json={"shared": True}, headers=_bearer(WEB_KEY))
    refused = client.patch(
        f"/chat/sessions/{own}", json={"title": "x"}, headers=_bearer(LAPTOP_KEY)
    )
    assert _http(refused, 403, "not_allowed")["fix"] is None


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ProviderUnavailableError("Cannot reach x"), "provider_unavailable"),
        (EnigramError("y"), "failed"),
    ],
)
def test_provider_unavailable_and_failed(notes_env, monkeypatch, error, code):  # noqa: F811
    async def broken(*args, **kwargs):
        raise error

    client, *_ = notes_env
    monkeypatch.setattr(http_api, "answer_routed", broken)
    monkeypatch.setattr("enigram.adapters.driving.mcp_server.answer_routed", broken)
    ask = {"question": "Who?"}
    body = _http(client.post("/query", json=ask, headers=_bearer(LAPTOP_KEY)), 502, code)
    assert body["detail"] == str(error)
    message, _ = _mcp_error(_call(client, "query_knowledge_base", ask), code)
    assert message == f"Error executing tool query_knowledge_base: {error}"


def test_not_configured_over_http(notes_env):  # noqa: F811
    client, *_ = notes_env
    _http(client.get("/auth/login"), 404, "not_configured")


async def test_not_configured_over_mcp(cfg):
    @asynccontextmanager
    async def lifespan(server):  # as over stdio: no store for memories
        yield AppContext(engine=lightrag_engine.LightRagEngine(FakeRag()))

    async with Client(create_server(cfg, lifespan=lifespan)) as client:
        result = await client.call_tool("add_memory", {"text": "a note"})
    dumped = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert "HTTP server" in _mcp_error(dumped, "not_configured")[0]


def test_other_errors_keep_their_shape(notes_env):  # noqa: F811
    client, *_ = notes_env
    missing = client.get("/jobs/99", headers=_bearer(WEB_KEY))
    assert (missing.status_code, missing.json()) == (404, {"detail": "No job 99"})
    invalid = client.post("/query", json={}, headers=_bearer(WEB_KEY))
    assert invalid.status_code == 422 and set(invalid.json()) == {"detail"}
    bad_args = _call(client, "query_knowledge_base", {})
    assert bad_args["isError"] and len(bad_args["content"]) == 1


def test_every_documented_code_is_tested_here():
    documented = set(re.findall(r"^\| `(\w+)` \|", DOC.read_text(), re.M))
    tested = set(re.findall(r'"([a-z_]+)"', Path(__file__).read_text()))
    assert documented and documented <= tested
