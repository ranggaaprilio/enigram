"""MemoryRepository on Postgres + pgvector: one own table, outside the knowledge index (no graph,
no LLM), so adding is synchronous and a search is one embedding call plus one query."""

import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime

import asyncpg
import numpy as np

from enigram.domain.errors import EnigramError
from enigram.domain.memory import MEMORY_MAX_CHARS, MEMORY_SEARCH_MAX, Memory, MemorySearch

log = logging.getLogger(__name__)

RESTORE_BATCH = 32  # texts per embedding call; one is at most MEMORY_MAX_CHARS
Embed = Callable[[list[str]], Awaitable[np.ndarray]]


def memory_schema(dim: int) -> str:
    # The dimension is fixed by the embedding model; another EMBED_DIM needs a new table.
    return f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS enigram_memories (
    id BIGSERIAL PRIMARY KEY,
    workspace TEXT NOT NULL,
    -- The name of the API key that added it (ENIGRAM_API_KEYS); NULL when the API has no keys.
    api_key TEXT,
    text TEXT NOT NULL,
    embedding vector({int(dim)}) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS enigram_memories_owner ON enigram_memories (workspace, api_key);
-- Which model made the vector; NULL for rows added before it was recorded.
ALTER TABLE enigram_memories ADD COLUMN IF NOT EXISTS embed_model TEXT;
"""


def _memory(row: asyncpg.Record, score: float = 0.0) -> Memory:
    return Memory(
        row["id"], row["text"], score, row["created_at"], row["api_key"], row["embed_model"]
    )


def _vector(values: Sequence[float]) -> str:
    """pgvector's text form, cast with ::vector, so no Python codec is needed."""
    return "[" + ",".join(f"{float(v):.7g}" for v in values) + "]"


class PostgresMemoryStore:
    """Every query is scoped to one workspace and one key name.

    Shares the job store's pool and never closes it. Memory text is never logged.
    """

    def __init__(
        self, pool: asyncpg.Pool, workspace: str, embed: Embed, dim: int, embed_model: str
    ):
        self.pool = pool
        self.workspace = workspace
        self.embed = embed
        self.dim = dim
        self.embed_model = embed_model
        self._other_models: list[str] = []

    async def ensure_schema(self) -> None:
        await self.pool.execute(memory_schema(self.dim))
        # Vectors from another model share the dimension but not the space: a search would
        # rank them at random. Found once here; add() only writes the current model.
        rows = await self.pool.fetch(
            "SELECT DISTINCT coalesce(embed_model, 'unknown') AS m FROM enigram_memories "
            "WHERE workspace = $1 AND embed_model IS DISTINCT FROM $2 ORDER BY m",
            self.workspace,
            self.embed_model,
        )
        self._other_models = [r["m"] for r in rows]

    def _guard_model(self) -> None:
        if self._other_models:
            raise EnigramError(
                f"Memories in workspace {self.workspace!r} were embedded with "
                f"{', '.join(self._other_models)}, not {self.embed_model}; delete them from "
                "enigram_memories (or switch EMBED_MODEL back) before using memory"
            )

    async def _embed(self, text: str) -> str:
        return (await self._embed_all([text]))[0]

    async def _embed_all(self, texts: list[str]) -> list[str]:
        try:
            vectors = np.asarray(await self.embed(texts))
        except Exception as e:  # the embedding client raises its own errors (Voyage down, ...)
            raise EnigramError(f"Embedding failed: {e}") from e
        if vectors.shape != (len(texts), self.dim):
            raise EnigramError(
                f"Embedding returned shape {vectors.shape}, expected ({len(texts)}, {self.dim})"
            )
        return [_vector(v) for v in vectors]

    async def add(self, text: str, api_key: str | None) -> tuple[int, datetime]:
        text = text.strip()
        if not text:
            raise EnigramError("A memory needs some text")
        if len(text) > MEMORY_MAX_CHARS:
            raise EnigramError(f"A memory is at most {MEMORY_MAX_CHARS} characters")
        self._guard_model()
        vector = await self._embed(text)
        row = await self.pool.fetchrow(
            "INSERT INTO enigram_memories (workspace, api_key, text, embedding, embed_model) "
            "VALUES ($1, $2, $3, $4::vector, $5) RETURNING id, created_at",
            self.workspace,
            api_key,
            text,
            vector,
            self.embed_model,
        )
        log.info("[memory] added %d for %s", row["id"], api_key or "-")
        return row["id"], row["created_at"]

    async def restore(self, items: list[tuple[str, str | None, datetime]]) -> None:
        self._guard_model()
        vectors: list[str] = []
        for start in range(0, len(items), RESTORE_BATCH):
            batch = items[start : start + RESTORE_BATCH]
            vectors += await self._embed_all([text for text, _, _ in batch])
        await self.pool.executemany(
            "INSERT INTO enigram_memories "
            "(workspace, api_key, text, embedding, embed_model, created_at) "
            "VALUES ($1, $2, $3, $4::vector, $5, $6)",
            [
                (self.workspace, key, text, vector, self.embed_model, at)
                for (text, key, at), vector in zip(items, vectors, strict=True)
            ],
        )
        log.info("[memory] restored %d", len(items))

    async def search(
        self, query: str, api_key: str | None, limit: int = 5, *, every_key: bool = False
    ) -> MemorySearch:
        """The key's memories (or with `every_key` every key's) nearest to `query` by cosine
        distance, best first."""
        query = query.strip()
        if not query:
            raise EnigramError("Search for something")
        if not 1 <= limit <= MEMORY_SEARCH_MAX:
            raise EnigramError(f"limit must be between 1 and {MEMORY_SEARCH_MAX}")
        self._guard_model()
        start = time.perf_counter()
        vector = await self._embed(query)
        embedded = time.perf_counter()
        # IS NOT DISTINCT FROM: without keys the name is NULL, and `= NULL` matches nothing.
        rows = await self.pool.fetch(
            "SELECT id, text, created_at, api_key, embed_model, "
            "1 - (embedding <=> $3::vector) AS score "
            "FROM enigram_memories WHERE workspace = $1 "
            "AND ($5 OR api_key IS NOT DISTINCT FROM $2) "
            "ORDER BY embedding <=> $3::vector, id LIMIT $4",
            self.workspace,
            api_key,
            vector,
            limit,
            every_key,
        )
        done = time.perf_counter()
        log.info(
            "[memory] search for %s: %d hits, embed %.3f s, sql %.3f s",
            api_key or "-",
            len(rows),
            embedded - start,
            done - embedded,
        )
        return MemorySearch(
            memories=[_memory(r, float(r["score"])) for r in rows],
            embed_secs=round(embedded - start, 4),
            search_secs=round(done - embedded, 4),
        )

    async def get(self, memory_id: int, api_key: str | None) -> Memory | None:
        """Another key's memory looks missing: no existence leak."""
        row = await self.pool.fetchrow(
            "SELECT id, text, created_at FROM enigram_memories "
            "WHERE workspace = $1 AND id = $2 AND api_key IS NOT DISTINCT FROM $3",
            self.workspace,
            memory_id,
            api_key,
        )
        return Memory(row["id"], row["text"], 0.0, row["created_at"]) if row else None

    async def list(
        self, api_key: str | None, *, every_key: bool = False, q: str = "", limit: int = 50
    ) -> list[Memory]:
        # No model guard: listing and text search read no vector.
        rows = await self.pool.fetch(
            "SELECT id, text, created_at, api_key, embed_model FROM enigram_memories "
            "WHERE workspace = $1 AND ($2 OR api_key IS NOT DISTINCT FROM $3) "
            "AND ($4 = '' OR strpos(lower(text), lower($4)) > 0) "
            "ORDER BY id DESC LIMIT $5",
            self.workspace,
            every_key,
            api_key,
            q.strip(),
            limit,
        )
        return [_memory(r) for r in rows]

    async def find(self, memory_id: int) -> Memory | None:
        row = await self.pool.fetchrow(
            "SELECT id, text, created_at, api_key, embed_model FROM enigram_memories "
            "WHERE workspace = $1 AND id = $2",
            self.workspace,
            memory_id,
        )
        return _memory(row) if row else None

    async def delete(self, memory_id: int) -> bool:
        status = await self.pool.execute(
            "DELETE FROM enigram_memories WHERE workspace = $1 AND id = $2",
            self.workspace,
            memory_id,
        )
        if deleted := status.endswith(" 1"):
            log.info("[memory] deleted %d", memory_id)
            # The last memory of an old model may be gone: search may work again.
            await self.ensure_schema()
        return deleted
