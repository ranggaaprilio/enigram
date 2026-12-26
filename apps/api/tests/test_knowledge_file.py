"""Export and import of notes, terms and memories: nothing lost, nothing doubled."""

import dataclasses
import json
import os
from uuid import uuid4

import asyncpg
import pytest
from code_fakes import FakeAnnotations, FakeCodeGraph, FakeTerms, fixture_graph
from pydantic import ValidationError
from test_memory import DIM, fake_embed
from test_server import FakeMemoryStore

from enigram.adapters.driven.postgres_annotations import PostgresAnnotations
from enigram.adapters.driven.postgres_memory import PostgresMemoryStore
from enigram.adapters.driven.postgres_terms import PostgresTerms
from enigram.application.annotations import NewAnnotation, create_annotation
from enigram.application.glossary import NewTerm, create_term
from enigram.application.knowledge_file import KnowledgeFile, export_knowledge, import_knowledge
from enigram.domain.errors import EnigramError

FIND = "src/app.service.ts#AppService.find"
HELPER = "src/app.service.ts#AppService.helper"


class Side:
    """One workspace: its stores, and a code graph where the repository has its own id."""

    def __init__(self, repo_id, notes=None, terms=None, memory=None):
        self.graph = FakeCodeGraph(fixture_graph())
        if repo_id != 1:
            self.graph.graphs[repo_id] = self.graph.graphs.pop(1)
            self.graph.repos[repo_id] = {**self.graph.repos.pop(1), "id": repo_id}
        self.repo_id = repo_id
        self.notes = notes or FakeAnnotations()
        self.terms = terms or FakeTerms()
        self.memory = memory or FakeMemoryStore()

    async def export(self):
        """Through JSON, as the file goes."""
        file = await export_knowledge("ws", self.graph, self.notes, self.terms, self.memory)
        return KnowledgeFile.model_validate_json(file.model_dump_json())

    async def take(self, file):
        return await import_knowledge(
            self.graph, self.notes, self.terms, self.memory, file, "importer"
        )

    def change(self, symbol_id, **changes):
        graph = self.graph.graphs[self.repo_id]
        symbols = [
            dataclasses.replace(s, **changes) if s.id == symbol_id else s for s in graph.symbols
        ]
        self.graph.graphs[self.repo_id] = dataclasses.replace(graph, symbols=symbols)


async def _fill(cfg, side):
    async def note(kind, ref, text, **kw):
        repo = side.repo_id if kind == "symbol" else None
        new = NewAnnotation(kind, ref, text, repo, **kw)
        return await create_annotation(cfg, side.graph, side.notes, new, "ann")

    await note("symbol", FIND, "Finds the user.", by="Ann Lee", note_type="business_rule")
    await note("symbol", HELPER, "Helps.", scope="body", proposed=True)
    await note("document", "handbook", "Out of date.")
    wrong = await note("symbol", FIND, "Wrong.")
    await side.notes.update(wrong.id, {"status": "rejected"}, "ann", "rejected")
    links = (
        {"kind": "symbol", "ref": FIND, "repo_id": side.repo_id, "method": "name_match"},
        {"kind": "document", "ref": "handbook"},
    )
    board = NewTerm("Board", "A shared page.", ("whiteboard",), links)
    await create_term(side.graph, side.terms, board, "ann", "maintainer")
    pixel = await create_term(side.graph, side.terms, NewTerm("Pixel"), "bob", "contributor")
    await side.terms.update(pixel.id, {"status": "rejected"})
    await side.memory.add("staging database", "laptop-a")
    await side.memory.add("deploy friday", None)


def _content(file):
    return file.model_dump(exclude={"exported_at", "workspace"})


async def _round_trip(cfg, one, two):
    await _fill(cfg, one)
    file = await one.export()
    assert (len(file.notes), len(file.terms), len(file.memories)) == (4, 2, 2)

    first = await two.take(file)

    assert first == {
        "notes": {"added": 4, "skipped": 0, "left_out": 0, "needs_verification": 0, "orphaned": 0},
        "terms": {"added": 2, "skipped": 0, "links_left_out": 0},
        "memories": {"added": 2, "skipped": 0},
        "missing_repos": [],
    }
    assert _content(await two.export()) == _content(file)
    note = next(n for n in await two.notes.list() if n.target_ref == FIND)
    assert (note.repo_id, note.author, note.status) == (two.repo_id, "ann", "verified")
    assert [(e.actor, e.action) for e in await two.notes.events(note.id)] == [
        ("importer", "created")
    ]

    again = await two.take(file)

    assert [again[k]["added"] for k in ("notes", "terms", "memories")] == [0, 0, 0]
    assert _content(await two.export()) == _content(file)


async def test_a_round_trip_keeps_everything_and_a_second_import_adds_nothing(cfg):
    await _round_trip(cfg, Side(1), Side(7))


@pytest.mark.postgres
async def test_a_round_trip_in_postgres(cfg):
    pool = await asyncpg.create_pool(os.environ["ENIGRAM_TEST_PG_DSN"])
    names = [f"test_{uuid4().hex[:8]}" for _ in range(2)]
    try:
        sides = []
        for repo_id, ws in zip((1, 7), names, strict=True):
            stores = (
                PostgresAnnotations(pool, ws),
                PostgresTerms(pool, ws),
                PostgresMemoryStore(pool, ws, fake_embed, DIM, "fake-embed"),
            )
            for store in stores:
                await store.ensure_schema()
            sides.append(Side(repo_id, *stores))
        await _round_trip(cfg, *sides)
        found = await sides[1].memory.search("staging database", "laptop-a")
        assert [m.text for m in found.memories] == ["staging database"]  # embedded again
    finally:
        for table in ("annotations", "terms", "enigram_memories"):
            await pool.execute(f"DELETE FROM {table} WHERE workspace = ANY($1)", names)
        await pool.close()


async def test_code_that_differs_flags_the_note_and_a_gone_symbol_orphans_it(cfg):
    one, two = Side(1), Side(7)
    for ref in (FIND, HELPER):
        new = NewAnnotation("symbol", ref, "x", 1, scope="body")
        await create_annotation(cfg, one.graph, one.notes, new, "ann")
    two.change(FIND, body_hash="changed")
    two.change(HELPER, id="src/z.ts#other", qualified_name="other", body_hash="z")

    done = (await two.take(await one.export()))["notes"]

    assert (done["added"], done["needs_verification"], done["orphaned"]) == (2, 1, 1)
    found = {n.target_ref: (n.status, n.reason) for n in await two.notes.list()}
    assert found == {FIND: ("needs_verification", "hash"), HELPER: ("orphaned", "orphan")}


async def test_a_note_edited_or_moved_after_the_import_is_not_added_again(cfg):
    one, two = Side(1), Side(7)
    for text in ("a", "b"):
        new = NewAnnotation("symbol", FIND, text, 1, scope="body")
        await create_annotation(cfg, one.graph, one.notes, new, "ann")
    file = await one.export()
    two.change(FIND, id="src/new.ts#AppService.find", file="src/new.ts")
    await two.take(file)
    moved = await two.notes.list()
    assert {n.target_ref for n in moved} == {"src/new.ts#AppService.find"}
    await two.notes.update(moved[0].id, {"text": "c"}, "ann", "edited")

    assert (await two.take(file))["notes"]["skipped"] == 2
    assert len(await two.notes.list()) == 2


async def test_a_repository_not_indexed_here_is_named_and_its_notes_come_later(cfg):
    one, two = Side(1), Side(7)
    await _fill(cfg, one)
    file = await one.export()
    repo = two.graph.repos.pop(7)

    done = await two.take(file)

    assert (done["notes"]["added"], done["notes"]["left_out"]) == (1, 3)
    assert done["terms"]["links_left_out"] == 1
    assert done["missing_repos"] == [{"url": repo["url"], "ref": repo["ref"], "left_out": 4}]
    two.graph.repos[7] = repo
    assert (await two.take(file))["notes"]["added"] == 3


async def test_a_note_whose_repository_was_deleted_stays_orphaned(cfg):
    one, two = Side(1), Side(7)
    await _fill(cfg, one)
    one.graph.repos.clear()

    assert (await two.take(await one.export()))["notes"]["left_out"] == 0

    note = next(n for n in await two.notes.list() if n.target_ref == FIND)
    assert (note.status, note.repo_id) == ("orphaned", None)


async def test_nothing_is_added_when_the_embedding_service_fails(cfg):
    one, two = Side(1), Side(7)
    await _fill(cfg, one)
    two.memory.error = "Embedding failed: down"

    with pytest.raises(EnigramError, match="Embedding failed"):
        await two.take(await one.export())

    assert (await two.notes.list(), await two.terms.list()) == ([], [])


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"note": []},
        {"notes": [{"text": "x"}]},
        {"terms": [{"name": "x"}]},
        {"memories": [{"text": "a\0b", "created_at": "2026-12-01T00:00:00Z"}]},
        {"workspace": "a\0b"},
    ],
)
def test_a_file_that_is_not_an_export_is_refused(change):
    with pytest.raises(ValidationError):
        KnowledgeFile.model_validate({"version": 1, **change})


async def test_a_term_with_a_useless_name_is_refused_before_anything_is_added(cfg):
    one, two = Side(1), Side(7)
    await _fill(cfg, one)
    data = json.loads((await one.export()).model_dump_json())
    data["terms"][1]["name"] = "unknown"

    with pytest.raises(EnigramError, match="needs a name"):
        await two.take(KnowledgeFile.model_validate(data))

    assert await two.memory.list(None, every_key=True) == []
