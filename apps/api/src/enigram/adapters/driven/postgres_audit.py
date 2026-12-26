"""The audit log, in the job store's database. Entries are only added and read, and kept for good:
they name their target instead of referencing it, so they outlive it."""

import json
from typing import Any

import asyncpg

from enigram.domain.audit import AuditEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    workspace TEXT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}',
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_events_workspace ON audit_events (workspace, id);
"""


class PostgresAuditLog:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def ensure_schema(self) -> None:
        await self.pool.execute(SCHEMA)

    async def add(
        self, workspace: str | None, actor: str, action: str, target: str, details: dict[str, Any]
    ) -> None:
        await self.pool.execute(
            "INSERT INTO audit_events (workspace, actor, action, target, details) "
            "VALUES ($1, $2, $3, $4, $5::jsonb)",
            workspace,
            actor,
            action,
            target,
            json.dumps(details),
        )

    async def list(
        self, workspace: str, *, server: bool = False, before: int | None = None, limit: int = 100
    ) -> list[AuditEvent]:
        rows = await self.pool.fetch(
            "SELECT * FROM audit_events WHERE (workspace = $1 OR ($2 AND workspace IS NULL)) "
            "AND ($3::bigint IS NULL OR id < $3) ORDER BY id DESC LIMIT $4",
            workspace,
            server,
            before,
            limit,
        )
        return [AuditEvent(**{**dict(r), "details": json.loads(r["details"])}) for r in rows]
