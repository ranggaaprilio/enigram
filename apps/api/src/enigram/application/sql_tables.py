"""Which tables a symbol's SQL reads and writes (plans/ontology-features.md, feature 4, S2):
`reads_table` and `writes_table` edges from the symbol to the table symbols of the DDL index
(application/ddl_index.py), from the SQL strings the sidecar found (sql.jsonl).

A string's `${...}` holes are filled before parsing: a hole alone on its line is dropped (an
optional clause such as umami's `${filterQuery}`), any other becomes `1`, and umami's `{{name}}`
parameters become a string. Tables inside a dropped hole are not seen ("omit rather than
guess"). The target of INSERT, UPDATE, DELETE and MERGE is written; every other table is read.
A name with no table in the DDL, or one that fits a table in two schemas (Postgres and
ClickHouse) without the query's dialect settling it, is an unresolved edge to the bare name."""

import logging
import re
from collections.abc import Callable
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from enigram.application.ddl_index import dialect_of
from enigram.domain.code import CodeEdge, CodeSymbol, SqlUse

log = logging.getLogger(__name__)

HOLE = "\x00"
PARAM = re.compile(r"\{\{\s*\w+(?:::\w+)?\s*\}\}")  # umami's {{websiteId::uuid}}
WRITES = (exp.Insert, exp.Update, exp.Delete, exp.Merge)
MAX_UNRESOLVED_SAMPLE = 10


def sql_text(use: SqlUse) -> str:
    """The SQL of `use` with its holes and parameters filled so that sqlglot can parse it."""
    text = use.parts[0] + "".join(HOLE + p for p in use.parts[1:])
    lines = [line for line in text.split("\n") if line.strip() != HOLE]
    return PARAM.sub("'x'", "\n".join(lines).replace(HOLE, "1"))


def _dialects(use: SqlUse) -> tuple[str, ...]:
    where = f"{use.symbol} {use.callee}".lower()
    return ("clickhouse",) if "clickhouse" in where else ("postgres", "clickhouse")


def _name(table: exp.Table) -> str:
    return f"{table.db}.{table.name}" if table.db else table.name


def tables_of(text: str, dialects: tuple[str, ...]) -> tuple[str, set[str], set[str]] | None:
    """(dialect, read names, written names) of the first dialect that parses `text`, else None."""
    for dialect in dialects:
        try:
            trees = [t for t in sqlglot.parse(text, read=dialect) if t is not None]
        except SqlglotError:
            continue
        if not trees or any(isinstance(t, exp.Command) for t in trees):
            continue  # sqlglot's fallback for syntax it does not know
        reads: set[str] = set()
        writes: set[str] = set()
        for tree in trees:
            ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
            targets = set()
            for node in tree.find_all(*WRITES):
                target = node.this.find(exp.Table) if node.this is not None else None
                if target is not None:
                    targets.add(id(target))
                    writes.add(_name(target))
            for t in tree.find_all(exp.Table):
                if id(t) not in targets and t.name and _name(t) not in ctes:
                    reads.add(_name(t))
        return dialect, reads, writes
    return None


class _Tables:
    """The DDL index's tables by full and bare name."""

    def __init__(self, symbols: list[CodeSymbol]):
        self.full: dict[str, list[CodeSymbol]] = {}
        self.bare: dict[str, list[CodeSymbol]] = {}
        for s in symbols:
            if s.kind == "table":
                self.full.setdefault(s.qualified_name, []).append(s)
                self.bare.setdefault(s.qualified_name.split(".")[-1], []).append(s)

    def resolve(self, name: str, dialect: str) -> CodeSymbol | None:
        # A name without a schema fits any schema's table: `website_event` in a ClickHouse query
        # is umami.website_event there, not the Postgres table of the same name.
        found = self.full.get(name, []) if "." in name else self.bare.get(name, [])
        if len(found) > 1:
            found = [s for s in found if dialect_of(s.file) == dialect]
        return found[0] if len(found) == 1 else None


def resolve_tables(symbols: list[CodeSymbol]) -> Callable[[str, str], CodeSymbol | None]:
    """(table name, dialect) → the DDL index's table symbol, or None (see _Tables.resolve)."""
    return _Tables(symbols).resolve


def table_edges(
    uses: list[SqlUse], symbols: list[CodeSymbol]
) -> tuple[list[CodeEdge], dict[str, Any]]:
    """One edge per symbol, table and kind, at the first use's line, and a report."""
    tables = _Tables(symbols)
    edges: dict[tuple[str, str, str], CodeEdge] = {}
    report: dict[str, Any] = {"sql": len(uses), "parsed": 0, "unparsed": 0}
    for use in uses:
        found = tables_of(sql_text(use), _dialects(use))
        if found is None:
            report["unparsed"] += 1
            continue
        report["parsed"] += 1
        dialect, reads, writes = found
        for kind, names in (("writes_table", writes), ("reads_table", reads)):
            for name in sorted(names):
                table = tables.resolve(name, dialect)
                dst = table.id if table else name.split(".")[-1]
                key = (use.symbol, dst, kind)
                if key not in edges:
                    resolved = table is not None
                    edges[key] = CodeEdge(use.symbol, dst, kind, use.file, use.line, resolved)
    out = sorted(edges.values(), key=lambda e: (e.src_file, e.line, e.kind, e.dst))
    report["reads_table"] = sum(e.kind == "reads_table" for e in out)
    report["writes_table"] = sum(e.kind == "writes_table" for e in out)
    unresolved = sorted({e.dst for e in out if not e.resolved})
    report["unresolved"] = sum(not e.resolved for e in out)
    report["unresolved_sample"] = unresolved[:MAX_UNRESOLVED_SAMPLE]
    if uses:
        log.info("[sql] %s", {k: v for k, v in report.items() if k != "unresolved_sample"})
    return out, report
