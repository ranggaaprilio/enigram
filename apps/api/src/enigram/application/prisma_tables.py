"""Which tables a symbol reads and writes through the Prisma client (plans/ontology-features.md,
feature 4, S4): `prisma.client.sessionLink.deleteMany(...)` is a `writes_table` edge to
`session_link`, the same edge kinds as the SQL strings (application/sql_tables.py).

The calls come from the sidecar's `calls_external` edges, whose target is the callee as written.
A call counts when its second-to-last name is the accessor of a model in a `schema.prisma` of
the repository (User → `user`, SessionLink → `sessionLink`) and its last name is a Prisma model
operation; the receiver (`prisma.client`, `tx`) is not checked. The model's table is its
`@@map("...")` name, else the model name. A table with no symbol in the DDL index is an
unresolved edge to its name. Nested writes (`create: {posts: {create: ...}}`) are not seen."""

import logging
import re
from pathlib import Path
from typing import Any

from enigram.application.ddl_index import SKIPPED_DIRS
from enigram.application.sql_tables import resolve_tables
from enigram.domain.code import CodeEdge, CodeSymbol

log = logging.getLogger(__name__)

READS = {
    "findMany", "findUnique", "findFirst", "findUniqueOrThrow", "findFirstOrThrow",
    "count", "aggregate", "groupBy",
}  # fmt: skip
WRITES = {
    "create", "createMany", "createManyAndReturn", "update", "updateMany",
    "updateManyAndReturn", "upsert", "delete", "deleteMany",
}  # fmt: skip
CALL = re.compile(r"\.(\w+)\.(\w+)$")
MODEL = re.compile(r"^model\s+(\w+)\s*\{(.*?)^\}", re.MULTILINE | re.DOTALL)
MAP = re.compile(r'@@map\(\s*(?:name:\s*)?"([^"]+)"\s*\)')
PROVIDER = re.compile(r'datasource\s+\w+\s*\{[^}]*provider\s*=\s*"(\w+)"', re.DOTALL)
DIALECTS = {"postgresql": "postgres", "postgres": "postgres", "mysql": "mysql", "sqlite": "sqlite"}
MAX_UNRESOLVED_SAMPLE = 10


def prisma_models(root: Path) -> tuple[dict[str, str], str]:
    """Model accessor → table name from every schema.prisma in the repository (tests and
    node_modules left out), and the datasource's dialect (Postgres when none is named)."""
    models: dict[str, str] = {}
    dialect = "postgres"
    for path in sorted(root.rglob("*.prisma")):
        if SKIPPED_DIRS & set(path.relative_to(root).parts[:-1]) or not path.is_file():
            continue
        text = path.read_text(errors="replace")
        if provider := PROVIDER.search(text):
            dialect = DIALECTS.get(provider[1], dialect)
        for m in MODEL.finditer(text):
            table = MAP.search(m[2])
            models[m[1][0].lower() + m[1][1:]] = table[1] if table else m[1]
    return models, dialect


def prisma_edges(
    root: Path, edges: list[CodeEdge], symbols: list[CodeSymbol]
) -> tuple[list[CodeEdge], dict[str, Any]]:
    """One edge per symbol, table and kind, at the first call's line, and a report; nothing when
    the repository has no Prisma schema."""
    models, dialect = prisma_models(root)
    if not models:
        return [], {}
    resolve = resolve_tables(symbols)
    out: dict[tuple[str, str, str], CodeEdge] = {}
    calls = 0
    for e in edges:
        m = CALL.search(e.dst) if e.kind == "calls_external" else None
        if not m or m[1] not in models or (m[2] not in READS and m[2] not in WRITES):
            continue
        calls += 1
        kind = "reads_table" if m[2] in READS else "writes_table"
        table = resolve(models[m[1]], dialect)
        dst = table.id if table else models[m[1]]
        if (e.src, dst, kind) not in out:
            out[(e.src, dst, kind)] = CodeEdge(e.src, dst, kind, e.src_file, e.line, bool(table))
    found = sorted(out.values(), key=lambda e: (e.src_file, e.line, e.kind, e.dst))
    unresolved = sorted({e.dst for e in found if not e.resolved})
    report: dict[str, Any] = {
        "models": len(models),
        "calls": calls,
        "reads_table": sum(e.kind == "reads_table" for e in found),
        "writes_table": sum(e.kind == "writes_table" for e in found),
        "unresolved": sum(not e.resolved for e in found),
        "unresolved_sample": unresolved[:MAX_UNRESOLVED_SAMPLE],
    }
    log.info("[prisma] %s", {k: v for k, v in report.items() if k != "unresolved_sample"})
    return found, report
