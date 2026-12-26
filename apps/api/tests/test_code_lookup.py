"""The MCP tools that read the code graph directly: find_symbol, get_flow, get_callers and
query_graph (its filters: test_query_graph_pg.py)."""

import dataclasses
import json
from urllib.parse import quote

import pytest
from code_fakes import SHA, call, fixture_graph, sym
from mcp import Client
from test_api import WEB_KEY, _bearer, _grant, fake_memory, notes_env  # noqa: F401 (fixtures)
from test_rbac_workspaces import LAPTOP, _call, keyed_ws  # noqa: F401 (fixture)
from test_server import REPO, _agent_world

from enigram.adapters.driving.mcp_server import create_server
from enigram.application import code_lookup
from enigram.application.ports import ParsedGraph
from enigram.domain.code import FlowSummary

AT = f"@{SHA[:12]}"
CONTROLLER = "src/app.controller.ts#AppController.find"
SERVICE = "src/app.service.ts#AppService.find"


async def _ask(cfg, lifespan, tool, args):
    async with Client(create_server(cfg, lifespan=lifespan)) as client:
        return await client.call_tool(tool, args)


def _refused(result, code):
    assert result.is_error
    assert json.loads(result.content[1].text)["code"] == code
    return result.content[0].text


async def test_find_symbol_prefers_the_whole_name(cfg):
    lifespan, state = _agent_world()
    await state["graph"].save_summaries(
        1, SHA, [FlowSummary(SERVICE, "symbol", "Loads a user.", ("h",))], "m"
    )

    exact, short = [
        (await _ask(cfg, lifespan, "find_symbol", {"name": name})).structured_content
        for name in ("AppService.find", "find")
    ]

    [match] = exact["matches"]
    assert (match["symbol"], match["summary"]) == (SERVICE, "Loads a user.")
    assert match["location"] == f"src/app.service.ts:10-15{AT}" and match["repo"] == REPO
    assert {m["symbol"] for m in short["matches"]} == {CONTROLLER, SERVICE}
    assert (short["total"], short["truncated"]) == (2, False)


async def test_get_flow_has_the_summary_and_the_direct_calls(cfg):
    lifespan, state = _agent_world()
    summaries = [
        FlowSummary(CONTROLLER, "flow", "Finds a user.", ("h",)),
        FlowSummary(SERVICE, "symbol", "Loads a user.", ("h",)),
    ]
    await state["graph"].save_summaries(1, SHA, summaries, "m")

    route = await _ask(cfg, lifespan, "get_flow", {"route": "GET /users/:id"})
    command = await _ask(cfg, lifespan, "get_flow", {"route": "bootstrap"})

    [flow] = route.structured_content["flows"]
    assert (flow["symbol"], flow["flow"]) == (CONTROLLER, "Finds a user.")
    assert flow["steps"] == [
        {
            "symbol": SERVICE,
            "location": f"src/app.service.ts:10-15{AT}",
            "summary": "Loads a user.",
        }
    ]
    [flow] = command.structured_content["flows"]
    assert (flow["kind"], flow["steps"], flow["flow"]) == ("cli_main", [], None)


def test_callers_match_the_http_api_and_cost_nothing(notes_env):  # noqa: F811
    client, store, *_ = notes_env
    symbol = client.get(f"/repos/1/symbols/{quote(SERVICE)}", headers=_bearer(WEB_KEY)).json()

    callers = _call(client, "get_callers", {"symbol": "AppService.find"})["structuredContent"]
    _call(client, "get_flow", {"route": "GET /users/:id"})
    _call(client, "find_symbol", {"name": "find"})

    assert [c["symbol"] for c in callers["callers"]] == [c["id"] for c in symbol["callers"]]
    assert callers["callers"][0]["location"] == f"src/app.controller.ts:8-11{AT}"
    assert store.tokens == [] and store.queries == []  # no model call, nothing logged


def test_query_graph_is_the_same_over_mcp_and_http_and_costs_nothing(notes_env):  # noqa: F811
    client, store, *_ = notes_env
    query = {"entrypoint": "http_route", "reaches": "AppService.helper", "note": "not_verified"}

    tool = _call(client, "query_graph", query)["structuredContent"]
    http = client.get("/repos/1/query", params=query, headers=_bearer(WEB_KEY)).json()
    calls = {"reached_from": CONTROLLER, "via": ["calls"], "depth": 1}
    one_call = client.get("/repos/1/query", params=calls, headers=_bearer(WEB_KEY)).json()

    assert tool == http
    [match] = http["matches"]
    assert (match["symbol"], match["routes"]) == (CONTROLLER, ["GET /users/:id"])
    assert match["location"] == f"src/app.controller.ts:8-11{AT}"
    assert [m["symbol"] for m in one_call["matches"]] == [SERVICE]
    assert store.tokens == [] and store.queries == []


async def test_refusals_carry_their_code(cfg):
    lifespan, state = _agent_world()
    for tool, args in (
        ("find_symbol", {"name": "Nope"}),
        ("get_flow", {"route": "GET /nope"}),
        ("get_callers", {"symbol": "Nope"}),
        ("query_graph", {"reaches": "Nope"}),
    ):
        _refused(await _ask(cfg, lifespan, tool, args), "not_found")
    ambiguous = await _ask(cfg, lifespan, "get_callers", {"symbol": "find"})
    assert SERVICE in _refused(ambiguous, "failed")

    await state["graph"].replace_repo(REPO, "v2", "b" * 40, [], fixture_graph())
    two = await _ask(cfg, lifespan, "get_callers", {"symbol": "AppService.find"})
    assert f"{REPO}@v2" in _refused(two, "failed")
    one = await _ask(cfg, lifespan, "get_callers", {"symbol": "AppService.find", "ref": "v2"})
    assert one.structured_content["ref"] == "v2"
    bad_ref = {"symbol": "AppService.find", "ref": "v9"}
    _refused(await _ask(cfg, lifespan, "get_callers", bad_ref), "repo_not_indexed")

    no_graph, _ = _agent_world(graph=False)
    _refused(await _ask(cfg, no_graph, "find_symbol", {"name": "x"}), "not_configured")


@pytest.mark.parametrize(
    ("tool", "args", "rows"),
    [
        ("find_symbol", {"name": "run"}, "matches"),
        ("get_flow", {"route": "GET /big"}, "flows"),
        ("get_callers", {"symbol": "Hub.go"}, "callers"),
        ("query_graph", {"name": "User*.run"}, "matches"),
    ],
)
async def test_a_large_result_is_cut_and_says_so(cfg, tool, args, rows):
    hub = sym("Hub.go", file="src/hub.ts")
    users = [sym(f"User{i}.run", file=f"src/users/{'x' * 60}{i}.ts") for i in range(600)]
    entry = dataclasses.replace(fixture_graph().entrypoints[0], route="GET /big")
    graph = ParsedGraph(
        [hub, *users],
        [call(u, hub, 1) for u in users] + [call(users[0], u, i) for i, u in enumerate(users)],
        [dataclasses.replace(entry, symbol=users[0].id) for _ in range(60)],
        {},
    )
    lifespan, state = _agent_world()
    state["graph"].graphs[1] = graph

    result = await _ask(cfg, lifespan, tool, args)

    data = result.structured_content
    assert data["truncated"] and 0 < len(data[rows]) < data["total"]
    assert sum(len(c.text) for c in result.content) < code_lookup.RESULT_MAX_CHARS + 1000
    if tool == "get_flow":
        assert data["flows"][0]["truncated"]
        assert len(data["flows"][0]["steps"]) == code_lookup.FLOW_STEPS_MAX


def test_the_role_is_the_one_of_get_annotations(keyed_ws):  # noqa: F811
    client, *_ = keyed_ws
    for tool, args in (
        ("get_annotations", {"symbol": "x"}),
        ("find_symbol", {"name": "x"}),
        ("get_flow", {"route": "x"}),
        ("get_callers", {"symbol": "x"}),
        ("query_graph", {"reaches": "x"}),
    ):
        outside = _call(client, tool, {**args, "workspace": "nope"})
        assert "workspace_not_found" in outside["content"][1]["text"], tool
        viewer = _call(client, tool, {**args, "workspace": "ws-a"})  # refused only by the graph
        assert "not_found" in viewer["content"][1]["text"], tool
