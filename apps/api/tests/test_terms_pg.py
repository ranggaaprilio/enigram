import os
from datetime import UTC, datetime
from uuid import uuid4

import asyncpg
import pytest

from enigram.adapters.driven.postgres_terms import PostgresTerms
from enigram.domain.errors import EnigramError, NotFound
from enigram.domain.term import TermLink

pytestmark = pytest.mark.postgres
LINK = TermLink("symbol", "src/a.ts#saveEventData", 1, "llm_pick")


@pytest.fixture
async def pool():
    pool = await asyncpg.create_pool(os.environ["ENIGRAM_TEST_PG_DSN"])
    yield pool
    await pool.close()


@pytest.fixture
async def terms(pool):
    terms = PostgresTerms(pool, f"test_{uuid4().hex[:8]}")
    await terms.ensure_schema()
    yield terms
    await pool.execute("DELETE FROM terms WHERE workspace = $1", terms.workspace)


def _fields(name, status="proposed", **kw):
    return {"name": name, "status": status, "verified_by": None, "verified_at": None, **kw}


async def test_round_trip_list_order_search_and_unique_names(terms):
    event = await terms.create(
        _fields(
            "Event data",
            description="Custom properties of an event.",
            synonyms=("custom properties",),
            links=(LINK,),
            generation_status="fallback",
        ),
        "drafts",
    )
    now = datetime.now(UTC)
    await terms.create(_fields("Website", "verified", verified_by="lead", verified_at=now), "lead")
    await terms.create(_fields("Pixel", "rejected"), "qa")

    got = await terms.get(event.id)
    assert got == event
    assert (got.synonyms, got.links, got.author) == (("custom properties",), (LINK,), "drafts")
    assert (await terms.find_name("EVENT DATA")).id == event.id
    assert [t.name for t in await terms.list()] == ["Website", "Event data"]
    assert [t.name for t in await terms.list(q="CUSTOM PROP")] == ["Event data"]
    assert [t.name for t in await terms.list(status="rejected")] == ["Pixel"]
    with pytest.raises(EnigramError, match="already exists"):
        await terms.create(_fields("website"), "qa")


async def test_update_and_delete(terms):
    term = await terms.create(_fields("Team"), "qa")
    await terms.create(_fields("Website"), "qa")

    changed = await terms.update(term.id, {"description": "A group.", "synonyms": ("group",)})

    assert (changed.description, changed.synonyms, changed.links) == ("A group.", ("group",), ())
    assert changed.updated_at > term.updated_at
    with pytest.raises(EnigramError, match="already exists"):
        await terms.update(term.id, {"name": "WEBSITE"})
    with pytest.raises(NotFound):
        await terms.update(999_999, {"description": "x"})
    assert await terms.delete(term.id) is True
    assert await terms.delete(term.id) is False
    assert await terms.get(term.id) is None
