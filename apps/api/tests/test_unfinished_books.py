"""IndexRun.unfinished: the failed books that a second run of the job may finish."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from enigram.application import indexing


@pytest.mark.parametrize(
    ("outcome", "status", "unfinished"),
    [
        ({"processed": 2, "failed": 0, "missing": 0, "other": 0}, "indexed", set()),
        ({"processed": 1, "failed": 1, "missing": 0, "other": 0}, "failed", {"a"}),
        (httpx.ConnectError("down"), "failed", {"a"}),
        (ValueError("bad chunk"), "failed", set()),
    ],
)
async def test_insert_all_names_the_books_another_run_may_finish(
    monkeypatch, outcome, status, unfinished
):
    async def insert(engine, state, book):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    @asynccontextmanager
    async def open_engine(require_index=True):
        yield None

    async def save_manifest(manifest):
        pass

    monkeypatch.setattr(indexing, "_insert_book", insert)
    manifest = {"books": {"a": {"status": "parsed"}}}

    found = await indexing._insert_all(
        SimpleNamespace(save_manifest=save_manifest),
        SimpleNamespace(open_engine=open_engine),
        manifest,
        ["a"],
    )

    assert (manifest["books"]["a"]["status"], found) == (status, unfinished)
