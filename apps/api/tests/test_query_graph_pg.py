"""query_graph on Postgres: each filter alone, two together, and the limits."""

import os
from uuid import uuid4

import asyncpg
import pytest
from code_fakes import SHA, call, fixture_graph, sym

from enigram.adapters.driven.postgres_annotations import PostgresAnnotations
from enigram.adapters.driven.postgres_code_graph import PostgresCodeGraph
from enigram.application import code_lookup
from enigram.application.code_lookup import GraphQuery, query_graph
from enigram.application.ports import ParsedGraph
from enigram.domain.code import CodeEdge, CodeEntrypoint
from enigram.domain.errors import InvalidArgument, NotFound

pytestmark = pytest.mark.postgres
URL = "https://github.com/org/app"
CONTROLLER = "src/app.controller.ts#AppController.find"
SERVICE = "src/app.service.ts#AppService.find"
HELPER = "src/app.service.ts#AppService.helper"
LOAD = "src/repo.ts#UserRepo.load"
IMPL = "src/repo.ts#SqlUserRepo.load"
BOOT = "src/main.ts#bootstrap"
TABLE = "db/schema.sql#users"


def _graph() -> ParsedGraph:
    """fixture_graph(), where the repository implementation also reads a table."""
    base = fixture_graph()
    table = sym("users", kind="table", file="db/schema.sql", parent="")
    reads = CodeEdge(IMPL, TABLE, "reads_table", "src/repo.ts", 7, True)
    return ParsedGraph([*base.symbols, table], [*base.edges, reads], base.entrypoints, base.report)


@pytest.fixture
async def world():
    pool = await asyncpg.create_pool(os.environ["ENIGRAM_TEST_PG_DSN"])
    workspace = f"test_{uuid4().hex[:8]}"
    graph, notes = PostgresCodeGraph(pool, workspace), PostgresAnnotations(pool, workspace)
    await graph.ensure_schema()
    await notes.ensure_schema()
    await graph.replace_repo(URL, None, SHA, [], _graph())
    yield graph, notes
    await pool.execute("DELETE FROM code_repos WHERE workspace = $1", workspace)
    await pool.execute("DELETE FROM annotations WHERE workspace = $1", workspace)
    await pool.close()


async def _ask(world, **query):
    graph, notes = world
    return await query_graph(graph, notes, await graph.list_repos(), GraphQuery(**query))


async def _ids(world, **query):
    return {m.symbol for m in (await _ask(world, **query)).matches}


async def _note(world, symbol, status):
    graph, notes = world
    [repo] = await graph.list_repos()
    fields = {"target_kind": "symbol", "target_ref": symbol, "repo_id": repo["id"]}
    fields |= {"text": "x", "author": "a", "owner": "a", "status": status}
    await notes.create(fields, "a")


@pytest.mark.parametrize(
    "query, expected",
    [
        ({"kind": "table"}, {TABLE}),
        ({"name": "appservice."}, {SERVICE, HELPER}),
        ({"name": "app*find"}, {CONTROLLER, SERVICE}),
        ({"name": "app_ervice"}, set()),  # _ and % are text, only * is a wildcard
        ({"file": "main.ts"}, {BOOT}),
        ({"entrypoint": "any"}, {CONTROLLER, BOOT}),
        ({"entrypoint": "cli_main"}, {BOOT}),
        ({"route": "get /users"}, {CONTROLLER}),
        ({"reaches": HELPER, "depth": 1}, {SERVICE}),
        ({"reaches": HELPER}, {SERVICE, CONTROLLER}),
        # A call to the interface counts as a call to its implementation, in both directions.
        ({"reaches": "SqlUserRepo.load", "depth": 1}, {SERVICE}),
        ({"reached_from": SERVICE, "depth": 1}, {HELPER, LOAD, IMPL}),
        ({"reached_from": CONTROLLER, "depth": 6}, {SERVICE, HELPER, LOAD, IMPL, TABLE}),
        ({"reached_from": CONTROLLER, "depth": 6, "via": ("calls",), "kind": "table"}, set()),
        ({"reaches": "users", "entrypoint": "http_route"}, {CONTROLLER}),
        ({"reaches": "users", "reached_from": CONTROLLER}, {SERVICE, IMPL}),
    ],
)
async def test_filters_alone_and_together(world, query, expected):
    assert await _ids(world, **query) == expected


async def test_a_match_has_its_lines_and_routes(world):
    [match] = (await _ask(world, route="/users/")).matches

    assert (match.repo, match.kind, match.routes) == (URL, "method", ["GET /users/:id"])
    assert match.location == f"src/app.controller.ts:8-11@{SHA[:12]}"


async def test_note_filters(world):
    await _note(world, SERVICE, "verified")
    await _note(world, HELPER, "needs_verification")
    await _note(world, CONTROLLER, "proposed")
    methods = {CONTROLLER, SERVICE, HELPER, LOAD, IMPL}

    assert await _ids(world, note="verified") == {SERVICE}
    assert await _ids(world, note="needs_verification") == {HELPER}
    assert await _ids(world, note="none", kind="method") == {LOAD, IMPL}
    assert await _ids(world, note="not_verified", kind="method") == methods - {SERVICE}
    # The question of the plan: routes that touch a table and have no verified note yet.
    question = {"entrypoint": "http_route", "reaches": "users", "note": "not_verified"}
    assert await _ids(world, **question) == {CONTROLLER}
    await _note(world, CONTROLLER, "verified")
    assert await _ids(world, **question) == set()


async def test_a_loop_ends_and_leaves_the_start_out(world):
    graph, notes = world
    a, b = sym("a", parent=""), sym("b", parent="")
    entries = [CodeEntrypoint(a.id, "root", "a", "generic")]
    loop = ParsedGraph([a, b], [call(a, b), call(b, a)], entries, {})
    await graph.replace_repo(URL, None, SHA, [], loop)

    assert await _ids(world, reached_from="a", depth=6) == {b.id}


@pytest.mark.parametrize(
    "query",
    [
        {"reaches": SERVICE, "depth": code_lookup.QUERY_DEPTH_MAX + 1},
        {"reaches": SERVICE, "depth": 0},
        {"reaches": SERVICE, "via": ("imports",)},
        {"kind": "tables"},
        {"entrypoint": "route"},
        {"note": "orphaned"},
    ],
)
async def test_values_outside_the_limits_are_refused(world, query):
    with pytest.raises(InvalidArgument) as refused:
        await _ask(world, **query)
    assert refused.value.code == "invalid_argument"


async def test_an_unknown_symbol_is_refused(world):
    with pytest.raises(NotFound):
        await _ask(world, reaches="Nope")


async def test_rows_are_limited_and_the_total_is_not(world, monkeypatch):
    monkeypatch.setattr(code_lookup, "QUERY_ROWS_MAX", 2)

    found = await _ask(world, kind="method")

    assert (len(found.matches), found.total, found.truncated) == (2, 5, True)
