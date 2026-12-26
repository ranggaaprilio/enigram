"""Snapshots: an older ref's code graph next to the repository's, seen only when asked for."""

import dataclasses
import json
from types import SimpleNamespace

import pytest
from code_fakes import SHA, FakeAnnotations, FakeCodeGraph, agent_graph, fixture_graph
from manifest_files import file_state
from test_api import (  # noqa: F401 (fixtures)
    LAPTOP_KEY,
    WEB_KEY,
    _bearer,
    _grant,
    _push,
    _signed,
    fake_memory,
    notes_env,
)
from test_rbac_workspaces import _call
from test_repos import fake_sync  # noqa: F401 (fixture)

from enigram.adapters.driving import worker
from enigram.application import repo_sync
from enigram.application.annotations import NewAnnotation, create_annotation
from enigram.application.snapshots import SNAPSHOTS_MAX, check_index_target
from enigram.domain.errors import EnigramError, InvalidArgument, RepoNotIndexed

URL = "https://github.com/org/app"
OLD = "b" * 40
SERVICE = "src/app.service.ts#AppService.find"
HELPER = "src/app.service.ts#AppService.helper"
CONTROLLER = "src/app.controller.ts#AppController.find"


def _old_graph():
    """fixture_graph() before a release: the service's code differs, the helper is missing and
    the route starts a function that is gone now."""
    g = fixture_graph()
    symbols = [
        dataclasses.replace(s, body_hash="old") if s.id == SERVICE else s
        for s in g.symbols
        if s.id != HELPER
    ]
    gone = dataclasses.replace(g.symbols[0], id="src/old.ts#ping", file="src/old.ts")
    entry = dataclasses.replace(g.entrypoints[0], symbol=gone.id, route="GET /ping")
    edges = [e for e in g.edges if e.dst != HELPER]
    return dataclasses.replace(
        g, symbols=[*symbols, gone], edges=edges, entrypoints=[*g.entrypoints, entry]
    )


async def _with_snapshot(graph, ref="v1"):
    return await graph.replace_repo(URL, ref, OLD, [], _old_graph(), snapshot=True)


async def test_only_a_lookup_that_names_the_ref_sees_a_snapshot(notes_env):  # noqa: F811
    client, _, graph, *_ = notes_env
    old = await _with_snapshot(graph)
    web = _bearer(WEB_KEY)

    assert [r["id"] for r in client.get("/repos", headers=web).json()] == [1]
    ready = _call(client, "check_readiness", {})["structuredContent"]
    assert [r["ref"] for r in ready["repos"]] == [None]
    now = _call(client, "find_symbol", {"name": "AppService.find"})["structuredContent"]
    assert [m["ref"] for m in now["matches"]] == [None]

    at_v1 = {"name": "AppService.find", "ref": "v1"}
    [match] = _call(client, "find_symbol", at_v1)["structuredContent"]["matches"]
    assert match["ref"] == "v1" and match["location"].endswith(f"@{OLD[:12]}")
    [flow] = _call(client, "get_flow", {"route": "GET /users/:id", "ref": "v1"})[
        "structuredContent"
    ]["flows"]
    assert flow["symbol"] == CONTROLLER and flow["ref"] == "v1"
    assert _call(client, "get_flow", {"route": "GET /ping"})["isError"]
    assert not _call(client, "get_flow", {"route": "GET /ping", "ref": "v1"}).get("isError")
    [row] = client.get("/repos/1/snapshots", headers=web).json()
    assert (row["id"], row["ref"], row["indexed_sha"]) == (old, "v1", OLD)


async def test_compare_refs_is_the_same_over_mcp_and_http(notes_env):  # noqa: F811
    client, store, graph, *_ = notes_env
    await graph.replace_repo(URL, None, SHA, [], fixture_graph())
    await _with_snapshot(graph)

    tool = _call(client, "compare_refs", {"from_ref": "v1"})["structuredContent"]
    http = client.get("/repos/1/diff", params={"from": "v1"}, headers=_bearer(WEB_KEY)).json()

    assert tool == http
    changes = {c["symbol"]: c for c in http["changes"]}
    assert {i: c["change"] for i, c in changes.items()} == {
        SERVICE: "changed",
        HELPER: "added",
        "src/old.ts#ping": "removed",
    }
    assert (http["added"], http["removed"], http["changed"]) == (1, 1, 1)
    assert (http["from_ref"], http["to_ref"], http["truncated"]) == ("v1", None, False)
    # A removed symbol is found at the old commit, with the route it served.
    assert changes["src/old.ts#ping"]["location"].endswith(f"@{OLD[:12]}")
    assert changes["src/old.ts#ping"]["routes"] == ["GET /ping"]
    assert changes[SERVICE]["location"].endswith(f"@{SHA[:12]}")
    one = _call(client, "compare_refs", {"from_ref": "v1", "file": "OLD.ts"})["structuredContent"]
    assert [c["symbol"] for c in one["changes"]] == ["src/old.ts#ping"] and one["added"] == 0
    assert store.tokens == []

    missing = client.get("/repos/1/diff", params={"from": "v9"}, headers=_bearer(WEB_KEY))
    assert (missing.status_code, missing.json()["code"]) == (422, "repo_not_indexed")
    refused = _call(client, "compare_refs", {"from_ref": "v9"})
    assert json.loads(refused["content"][1]["text"])["code"] == "repo_not_indexed"
    await graph.replace_repo(URL, "dev", SHA, [], fixture_graph())
    two = _call(client, "compare_refs", {"from_ref": "v1"})
    assert json.loads(two["content"][1]["text"])["code"] == "invalid_argument"


def test_creating_one_needs_a_maintainer_and_queues_a_job(notes_env):  # noqa: F811
    client, store, *_ = notes_env
    _grant(store, "laptop-a", "contributor")
    _grant(store, "web", "maintainer")
    post = {"json": {"ref": "v1"}, "headers": _bearer(WEB_KEY)}

    assert (
        client.post(
            "/repos/1/snapshots", json={"ref": "v1"}, headers=_bearer(LAPTOP_KEY)
        ).status_code
        == 403
    )
    made = client.post("/repos/1/snapshots", **post)
    assert made.status_code == 202
    payload = {"url": URL, "ref": "v1", "snapshot": True, "api_key": "web"}
    assert made.json()["job"]["payload"] == payload
    assert client.post("/repos/1/snapshots", **post).status_code == 409  # already queued
    bad = client.post("/repos/1/snapshots", json={"ref": "--x"}, headers=_bearer(WEB_KEY))
    assert bad.status_code == 422


def test_a_waiting_snapshot_does_not_swallow_a_push(notes_env):  # noqa: F811
    client, store, *_ = notes_env
    _grant(store, "web", "admin")
    web = _bearer(WEB_KEY)
    secret = client.post("/repos/1/secret", headers=web).json()["secret"]
    snapshot = client.post("/repos/1/snapshots", json={"ref": "v1"}, headers=web).json()["job"]

    body = _push()
    pushed = client.post("/repos/1/webhook", content=body, headers=_signed(body, secret))

    assert pushed.status_code == 202 and pushed.json()["job"]["id"] != snapshot["id"]


async def test_what_a_snapshot_does_not_have_is_refused(notes_env):  # noqa: F811
    client, store, graph, notes, _ = notes_env
    _grant(store, "web", "admin")
    old = await _with_snapshot(graph)
    web = _bearer(WEB_KEY)

    for path in (f"/repos/{old}/secret", f"/repos/{old}/symbols/x/review"):
        assert client.post(path, headers=web, json={}).status_code == 422, path
    assert (
        client.post(f"/repos/{old}/snapshots", headers=web, json={"ref": "v2"}).status_code == 422
    )
    again = client.post("/repos", headers=web, json={"url": URL, "ref": "v1"})
    assert again.status_code == 422 and "snapshot" in again.json()["detail"]
    with pytest.raises(EnigramError, match="a snapshot has no notes"):
        await create_annotation(
            None, graph, notes, NewAnnotation("symbol", SERVICE, "x", old), "web"
        )


async def test_the_limits_of_an_index_target():
    graph = FakeCodeGraph(agent_graph())

    async def check(ref, url=URL, snapshot=True, **kw):
        await check_index_target(graph, url, ref, snapshot=snapshot, **kw)

    with pytest.raises(InvalidArgument):
        await check(None)
    with pytest.raises(RepoNotIndexed):
        await check("v1", url="https://github.com/org/other")
    for i in range(SNAPSHOTS_MAX - 1):
        await _with_snapshot(graph, f"v{i}")
    await check("v9")
    with pytest.raises(EnigramError, match="already has"):
        await check("v9", queued={"v8"})  # one is waiting already
    await _with_snapshot(graph, "v9")
    with pytest.raises(EnigramError, match=f"already has {SNAPSHOTS_MAX} snapshots"):
        await check("v10")
    await check("v9")  # the same ref again
    await graph.replace_repo(URL, "dev", SHA, [], fixture_graph())
    with pytest.raises(EnigramError, match="already indexed as a repository"):
        await check("dev")
    with pytest.raises(EnigramError, match="stored as a snapshot"):
        await check("v9", snapshot=False)


async def test_a_snapshot_reads_no_markdown_and_keeps_no_clone(
    cfg,
    deps,
    fake_sync,  # noqa: F811
    monkeypatch,
):
    seen = []

    async def index_code(*args, **kw):
        seen.append((kw["snapshot"], kw["notes"]))
        return {"commit_sha": OLD}

    monkeypatch.setattr(repo_sync, "index_code", index_code)
    fake_sync.tree = {"tsconfig.json": "{}", "README.md": "# Readme"}

    result = await repo_sync.index_repo(
        cfg,
        deps,
        URL,
        "v1",
        state=file_state(cfg),
        graph=FakeCodeGraph(agent_graph()),
        notes=FakeAnnotations(),
        snapshot=True,
    )

    assert seen == [(True, None)]
    assert (result["files"], fake_sync.indexed, fake_sync.deleted) == (0, [], [])
    assert result["code"] == {"commit_sha": OLD}  # no store


async def test_deleting_the_repository_deletes_its_snapshots(cfg):
    graph = FakeCodeGraph(agent_graph())
    old = await _with_snapshot(graph)
    await _with_snapshot(graph, "v2")

    await repo_sync.delete_repo_job(cfg, graph, FakeAnnotations(), old)
    assert sorted(r["ref"] or "" for r in graph.repos.values()) == ["", "v2"]
    await repo_sync.delete_repo_job(cfg, graph, FakeAnnotations(), 1)
    assert graph.repos == {}


async def test_the_worker_passes_the_flag_and_polls_no_snapshot(monkeypatch):
    graph = FakeCodeGraph(agent_graph())
    await _with_snapshot(graph)
    asked = []

    async def none(*a, **kw):
        return []

    monkeypatch.setattr(worker, "remote_head", lambda url, ref, token=None: asked.append(ref))
    monkeypatch.setattr(worker, "token_for", none)
    await worker.poll_repos(None, SimpleNamespace(active_jobs=none), graph)

    assert asked == [None]
