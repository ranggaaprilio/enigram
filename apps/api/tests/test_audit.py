"""The audit log: which changes are recorded, by whom, and who may read it."""

import asyncio
import os
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest
from code_fakes import FakeAuditLog, FakePrincipals
from manifest_files import save_manifest
from test_api import LAPTOP_KEY, WEB_KEY, _bearer, _mcp, _upload, fake_memory, keyed_env  # noqa: F401
from test_worker import FakeJobStore

from enigram.adapters.driven.postgres_audit import PostgresAuditLog
from enigram.application.audit import record
from enigram.domain.access import check_principal_name
from enigram.domain.audit import ANONYMOUS, CLI, SERVER
from enigram.domain.errors import EnigramError

URL = "https://github.com/org/app"


def _grant(store, name, role, owner=False):
    row = next(r for r in store.principals.rows.values() if r["name"] == name)
    row["owner"] = owner
    store.principals.members[("default", row["id"])] = role


@pytest.fixture
def admin_env(keyed_env):  # noqa: F811
    client, store, _ = keyed_env
    _grant(store, "web", "admin")
    client.headers.update(_bearer(WEB_KEY))
    store.audit.events.clear()  # the keys imported at start
    return client, store


def _seen(store):
    return [(e.workspace, e.actor, e.action, e.target, e.details) for e in store.audit.events]


def test_members_and_keys(admin_env):
    client, store = admin_env
    key = client.post("/keys", json={"name": "bot", "role": "viewer"}).json()["key"]
    client.put("/members/bot", json={"role": "contributor"})
    client.delete("/members/laptop-a")
    client.delete("/keys/bot")

    assert _seen(store) == [
        ("default", "web", "key.create", "bot", {"role": "viewer"}),
        ("default", "web", "member.role", "bot", {"old": "viewer", "role": "contributor"}),
        ("default", "web", "member.remove", "laptop-a", {"old": "maintainer"}),
        ("default", "web", "key.revoke", "bot", {}),
    ]
    assert key not in str(store.audit.events)


@pytest.mark.parametrize("actor", [CLI, SERVER, ANONYMOUS])
def test_no_key_can_be_named_like_a_system_actor(admin_env, actor):
    client, _ = admin_env
    with pytest.raises(EnigramError):
        check_principal_name(actor)
    assert client.post("/keys", json={"name": actor, "role": "viewer"}).status_code == 422


def test_a_memory_is_recorded_when_deleted_over_rest_and_over_mcp(admin_env):
    client, store = admin_env

    def tool(name, arguments):
        done = _mcp(client, "tools/call", {"name": name, "arguments": arguments}, {})
        assert '"isError":true' not in done.text.replace(" ", ""), done.text

    tool("add_memory", {"text": "one"})
    tool("add_memory", {"text": "two"})
    first, second = sorted(m["id"] for m in client.get("/memories").json())
    tool("delete_memory", {"memory_id": first})
    assert client.delete(f"/memories/{second}").status_code == 204
    assert _seen(store) == [
        ("default", "web", "memory.delete", str(first), {}),
        ("default", "web", "memory.delete", str(second), {}),
    ]


def test_a_refused_change_is_not_recorded(admin_env):
    client, store = admin_env
    assert client.delete("/members/web").status_code == 422  # the last admin
    assert client.delete("/keys/nobody").status_code == 404
    assert client.delete("/documents/nothing").status_code == 404
    assert store.audit.events == []


@pytest.mark.parametrize(
    ("method", "path", "json", "action", "target"),
    [
        ("POST", "/repos", {"url": URL, "ref": "v2"}, "repo.index", URL),
        ("DELETE", "/documents/paper", None, "document.delete", "paper"),
        (
            "POST",
            "/graph/entity/edit",
            {"name": "A", "description": "private words"},
            "graph.edit_entity",
            "A",
        ),
        (
            "POST",
            "/graph/entity/merge",
            {"sources": ["A", "B"], "target": "C"},
            "graph.merge_entities",
            "A, B -> C",
        ),
        ("DELETE", "/graph/entity/CI%2FCD", None, "graph.delete_entity", "CI/CD"),
        ("DELETE", "/graph/relation?source=A&target=B", None, "graph.delete_relation", "A -> B"),
    ],
)
def test_a_queued_change_names_its_job(admin_env, pg_cfg, method, path, json, action, target):
    client, store = admin_env
    save_manifest(pg_cfg, {"books": {"paper": {"status": "indexed"}}})
    assert client.request(method, path, json=json).status_code == 202
    (event,) = store.audit.events
    assert (event.action, event.target, event.actor) == (action, target, "web")
    assert event.details["job"] == store.jobs[0].id
    assert "private words" not in str(event)


def test_uploads_and_schema_files(admin_env):
    client, store = admin_env
    _upload(client, "Paper One.pdf")
    client.post("/schema", files={"file": ("db.sql", b"-- v1", "application/sql")})
    client.delete("/schema/db.sql")
    assert [(e.action, e.target) for e in store.audit.events] == [
        ("document.upload", "Paper-One"),
        ("schema.upload", "db.sql"),
        ("schema.delete", "db.sql"),
    ]


def test_a_deleted_term_and_a_new_workspace(admin_env):
    client, store = admin_env
    term = client.post("/terms", json={"name": "Board", "description": "A page."}).json()
    client.delete(f"/terms/{term['id']}")
    _grant(store, "web", "admin", owner=True)
    client.post("/workspaces", json={"name": "ws-a"})
    assert [(e.workspace, e.action, e.target) for e in store.audit.events] == [
        ("default", "term.delete", str(term["id"])),
        ("ws-a", "workspace.create", "ws-a"),
    ]


def test_admins_read_it_and_only_an_owner_sees_the_server(admin_env):
    client, store = admin_env
    for args in [("default", "a"), (None, "b"), ("other", "c"), ("default", "d")]:
        asyncio.run(store.audit.add(args[0], "x", "key.create", args[1], {}))

    def targets(**params):
        return [e["target"] for e in client.get("/audit", params=params).json()]

    assert client.get("/audit", headers=_bearer(LAPTOP_KEY)).status_code == 403  # a maintainer
    assert targets() == ["d", "a"]
    assert targets(limit=1) == ["d"]
    assert targets(before=4) == ["a"]
    _grant(store, "web", "admin", owner=True)
    assert targets() == ["d", "b", "a"]


def test_a_log_that_cannot_be_written_does_not_undo_the_change(admin_env, monkeypatch, caplog):
    client, store = admin_env

    async def down(*args):
        raise OSError("no database")

    monkeypatch.setattr(store.audit, "add", down)
    made = client.post("/keys", json={"name": "bot", "role": "viewer"})
    assert made.status_code == 201 and made.json()["key"]
    assert "[audit] not stored: default web key.create bot" in caplog.text


def test_keys_from_the_environment_are_recorded_at_start(keyed_env):  # noqa: F811
    _, store, _ = keyed_env
    assert _seen(store) == [
        (None, SERVER, "key.import", "laptop-a", {}),
        (None, SERVER, "key.import", "web", {}),
    ]


async def test_the_cli_records_its_changes(pg_cfg, monkeypatch):
    from argparse import Namespace

    from enigram import bootstrap
    from enigram.adapters.driving.cli import _principals

    store, audit = FakeJobStore(), FakeAuditLog()
    principals = FakePrincipals()
    await store.add_workspace("default")

    async def give(value):
        return value

    deps = SimpleNamespace(
        open_store=lambda: give(store),
        new_principals=lambda s: give(principals),
        new_audit=lambda s: give(audit),
    )
    monkeypatch.setattr(bootstrap, "build_deps", lambda cfg: deps)
    for command, extra in [
        ("add-key", {"role": "viewer"}),
        ("role", {"role": "admin", "workspace": "default"}),
        ("role", {"role": "none", "workspace": "default"}),
        ("owner", {"off": False}),
        ("revoke", {}),
        ("list", {}),
    ]:
        await _principals(pg_cfg, Namespace(principals_command=command, name="bot", **extra))

    assert [(e.workspace, e.actor, e.action, e.details) for e in audit.events] == [
        ("default", CLI, "key.create", {"role": "viewer"}),
        ("default", CLI, "member.role", {"role": "admin"}),
        ("default", CLI, "member.remove", {"role": None}),
        (None, CLI, "owner.set", {"owner": True}),
        (None, CLI, "key.revoke", {}),
    ]


@pytest.mark.postgres
async def test_the_log_in_postgres():
    pool = await asyncpg.create_pool(os.environ["ENIGRAM_TEST_PG_DSN"])
    ws, other = f"a-{uuid4().hex[:8]}", f"b-{uuid4().hex[:8]}"
    try:
        audit = PostgresAuditLog(pool)
        await audit.ensure_schema()
        await record(audit, ws, "web", "member.role", "ann", old=None, role="admin")
        await record(audit, other, "web", "key.create", "bot")
        await record(audit, None, CLI, "owner.set", ws, owner=True)
        await record(audit, ws, "web", "note.delete", "7", on="src/a.ts#f")

        mine = await audit.list(ws)
        assert [(e.action, e.target) for e in mine] == [
            ("note.delete", "7"),
            ("member.role", "ann"),
        ]
        assert mine[1].details == {"old": None, "role": "admin"}
        assert (await audit.list(ws, before=mine[0].id)) == mine[1:]
        assert (await audit.list(ws, limit=1)) == mine[:1]
        assert ws in [e.target for e in await audit.list(ws, server=True)]
    finally:
        await pool.execute(
            "DELETE FROM audit_events WHERE workspace = ANY($1) OR target = $2", [ws, other], ws
        )
        await pool.close()


def test_export_and_import_are_for_admins_and_recorded(admin_env):
    client, store = admin_env
    client.post("/terms", json={"name": "Board", "description": "A page."})
    file = client.get("/knowledge/export").json()
    assert (file["version"], [t["name"] for t in file["terms"]]) == (1, ["Board"])
    file["terms"][0]["name"] = "Pixel"

    done = client.post("/knowledge/import", json=file)

    assert done.status_code == 200 and done.json()["terms"]["added"] == 1
    assert client.post("/knowledge/import", json={"version": 2}).status_code == 422
    assert [(e.action, e.target, e.details) for e in store.audit.events] == [
        ("knowledge.export", "default", {"notes": 0, "terms": 1, "memories": 0}),
        (
            "knowledge.import",
            "default",
            {"notes": 0, "terms": 1, "memories": 0, "memory_keys": []},
        ),
    ]
    laptop = _bearer(LAPTOP_KEY)  # a maintainer
    assert client.get("/knowledge/export", headers=laptop).status_code == 403
    assert client.post("/knowledge/import", json=file, headers=laptop).status_code == 403


def test_an_import_that_stops_halfway_is_recorded(admin_env, monkeypatch):
    client, store = admin_env
    at = "2026-12-01T00:00:00Z"
    memory = {"text": "one", "api_key": "laptop-a", "created_at": at}
    term = {"name": "Board", "status": "verified", "author": "ann", "created_at": at}

    async def down(*args):
        raise OSError("connection lost")

    monkeypatch.setattr(store.terms, "create", down)
    with pytest.raises(OSError):
        client.post("/knowledge/import", json={"version": 1, "memories": [memory], "terms": [term]})

    assert len(client.get("/memories").json()) == 1  # what was stored before it stopped
    (event,) = store.audit.events
    assert event.action == "knowledge.import"
    assert event.details == {"memory_keys": ["laptop-a"], "failed": True}
