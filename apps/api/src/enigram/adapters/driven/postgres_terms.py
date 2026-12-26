"""TermRepository on Postgres (asyncpg): one `terms` table sharing the job store's pool. Links
and synonyms are JSONB on the row: nothing queries them across terms (the glossary does not feed
retrieval, plans/ontology-features.md feature 3, owner decision 2026-12-12)."""

import json
from typing import Any

import asyncpg

from enigram.domain.errors import EnigramError, NotFound
from enigram.domain.term import Term, TermLink

SCHEMA = """
CREATE TABLE IF NOT EXISTS terms (
    id BIGSERIAL PRIMARY KEY,
    workspace TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    synonyms JSONB NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    generation_status TEXT NOT NULL DEFAULT 'ok',
    links JSONB NOT NULL DEFAULT '[]',
    author TEXT NOT NULL,
    verified_by TEXT,
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS terms_name ON terms (workspace, lower(name));
"""

COLUMNS = (
    "name",
    "description",
    "status",
    "generation_status",
    "verified_by",
    "verified_at",
    "created_at",  # an imported term keeps its own
)


def _term(row: asyncpg.Record) -> Term:
    return Term(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        synonyms=tuple(json.loads(row["synonyms"])),
        status=row["status"],
        generation_status=row["generation_status"],
        links=tuple(TermLink(**link) for link in json.loads(row["links"])),
        author=row["author"],
        verified_by=row["verified_by"],
        verified_at=row["verified_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _values(fields: dict[str, Any]) -> dict[str, Any]:
    """Column -> value, with synonyms and links as JSON text."""
    out = {k: v for k, v in fields.items() if k in COLUMNS}
    if "synonyms" in fields:
        out["synonyms"] = json.dumps(list(fields["synonyms"]))
    if "links" in fields:
        out["links"] = json.dumps([vars(link) for link in fields["links"]])
    return out


class PostgresTerms:
    def __init__(self, pool: asyncpg.Pool, workspace: str):
        self.pool, self.workspace = pool, workspace

    async def ensure_schema(self) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(SCHEMA)

    async def create(self, fields: dict[str, Any], actor: str) -> Term:
        values = {**_values(fields), "author": actor}
        names = ", ".join(values)
        marks = ", ".join(f"${i}" for i in range(2, len(values) + 2))
        try:
            row = await self.pool.fetchrow(
                f"INSERT INTO terms (workspace, {names}) VALUES ($1, {marks}) RETURNING *",
                self.workspace,
                *values.values(),
            )
        except asyncpg.UniqueViolationError as e:
            raise EnigramError(f"A term named {fields['name']!r} already exists") from e
        return _term(row)

    async def get(self, term_id: int) -> Term | None:
        row = await self.pool.fetchrow(
            "SELECT * FROM terms WHERE workspace = $1 AND id = $2", self.workspace, term_id
        )
        return _term(row) if row else None

    async def find_name(self, name: str) -> Term | None:
        row = await self.pool.fetchrow(
            "SELECT * FROM terms WHERE workspace = $1 AND lower(name) = lower($2)",
            self.workspace,
            name,
        )
        return _term(row) if row else None

    async def list(self, *, status: str | None = None, q: str = "", limit: int = 200) -> list[Term]:
        rows = await self.pool.fetch(
            """SELECT * FROM terms WHERE workspace = $1
               AND (CASE WHEN $2::text IS NULL THEN status <> 'rejected' ELSE status = $2 END)
               AND ($3 = '' OR strpos(lower(name || ' ' || synonyms::text || ' ' || description),
                                      lower($3)) > 0)
               ORDER BY status <> 'verified', lower(name) LIMIT $4""",
            self.workspace,
            status,
            q,
            limit,
        )
        return [_term(r) for r in rows]

    async def update(self, term_id: int, fields: dict[str, Any]) -> Term:
        values = _values(fields)
        sets = "".join(f"{k} = ${i}, " for i, k in enumerate(values, 3))
        try:
            row = await self.pool.fetchrow(
                f"UPDATE terms SET {sets}updated_at = now() "
                "WHERE workspace = $1 AND id = $2 RETURNING *",
                self.workspace,
                term_id,
                *values.values(),
            )
        except asyncpg.UniqueViolationError as e:
            raise EnigramError(f"A term named {fields.get('name')!r} already exists") from e
        if row is None:
            raise NotFound(f"No term {term_id}")
        return _term(row)

    async def delete(self, term_id: int) -> bool:
        done = await self.pool.execute(
            "DELETE FROM terms WHERE workspace = $1 AND id = $2", self.workspace, term_id
        )
        return done.endswith(" 1")
