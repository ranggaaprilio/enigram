"""The tables and columns a repository's SQL files define (plans/ontology-features.md, feature 4,
D1), as code-graph symbols: kind `table` (at its CREATE TABLE) and `column` (at the statement
that added it), and a `references` edge from a foreign-key column to its table.

The files of one migrations folder are one sequence, applied in path order (01_init before
02_x); any other .sql file (schema.sql) is a sequence of its own. When the folder holding a
migrations folder also holds a .sql file (db/clickhouse/schema.sql beside db/clickhouse/
migrations), that file is the schema and the migrations, which upgrade old installs from a base
the repository no longer has, are skipped. A statement sqlglot cannot parse, or one that alters
a table the sequence never created, is counted, never fatal.

The workspace's uploaded schema files (plans/workspace-ddl.md, W1) join as
`workspace-schema/<name>.sql`, in name order, at the end of the last repository sequence of their
dialect, so their CREATE TABLE replaces a table of that name and their ALTER TABLE extends one;
without such a sequence they are one of their own."""

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from enigram.domain.code import CodeEdge, CodeSymbol
from enigram.domain.pii import pii_mark

log = logging.getLogger(__name__)
# sqlglot warns once per statement it falls back on (ClickHouse projections, ...); the report
# counts those as unparsed instead.
logging.getLogger("sqlglot").setLevel(logging.ERROR)

RENAME_TABLE = re.compile(r"^TABLE\s+(.+)$", re.IGNORECASE | re.DOTALL)
SKIPPED_DIRS = {"node_modules", ".git", "test", "tests", "__tests__", "fixtures", "e2e"}
DIALECTS = ("clickhouse", "mysql", "sqlite", "tsql", "bigquery", "snowflake")
UPLOADED_DIR = "workspace-schema"


@dataclass
class _Column:
    name: str
    type: str
    not_null: bool
    file: str
    start: int
    end: int
    body: str
    primary: bool = False
    references: str = ""  # the referenced table's name


@dataclass
class _Table:
    name: str
    file: str
    start: int
    end: int
    body: str
    columns: dict[str, _Column] = field(default_factory=dict)


@dataclass
class _Statement:
    file: str
    start: int
    end: int
    text: str  # from the first token to the last, what sqlglot parses
    lines: tuple[str, ...] = ()  # the whole source lines start..end, what a symbol stores


def dialect_of(path: str) -> str:
    """The dialect a path names (db/clickhouse/..., mysql/...), Postgres otherwise."""
    lowered = path.lower()
    return next((d for d in DIALECTS if d in lowered), "postgres")


def _folder(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def sequences(root: Path) -> tuple[list[list[str]], list[str]]:
    """Repository-relative .sql paths grouped into sequences, each in apply order, and the
    migrations folders skipped for a schema file beside them."""
    groups: dict[str, list[str]] = {}
    migrations: set[str] = set()
    for path in sorted(root.rglob("*.sql")):
        rel = path.relative_to(root)
        if SKIPPED_DIRS & set(rel.parts[:-1]) or not path.is_file():
            continue
        parts = rel.parts
        cut = next((i for i, p in enumerate(parts[:-1]) if "migration" in p.lower()), None)
        key = "/".join(parts[: cut + 1]) if cut is not None else rel.as_posix()
        if cut is not None:
            migrations.add(key)
        groups.setdefault(key, []).append(rel.as_posix())
    standalone = {_folder(k) for k in groups if k not in migrations}
    skipped = sorted(m for m in migrations if _folder(m) in standalone)
    kept = [sorted(files) for key, files in sorted(groups.items()) if key not in skipped]
    return kept, skipped


def statements(text: str, file: str, dialect: str) -> list[_Statement]:
    """The file split at top-level semicolons by sqlglot's tokenizer, with each statement's
    lines and its source text (comments between statements dropped)."""
    try:
        tokens = sqlglot.Dialect.get_or_raise(dialect).tokenize(text)
    except SqlglotError:
        whole = tuple(text.split("\n"))
        return [_Statement(file, 1, len(whole), text, whole)] if text.strip() else []
    source = text.split("\n")
    out, current = [], []
    for token in [*tokens, None]:
        if token is None or token.token_type == TokenType.SEMICOLON:
            if current:
                first, last = current[0], current[-1]
                body = text[first.start : last.end + 1]
                lines = tuple(source[first.line - 1 : last.line])
                out.append(_Statement(file, first.line, last.line, body, lines))
            current = []
        else:
            current.append(token)
    return out


def _name(table: exp.Table | None) -> str:
    if table is None:
        return ""
    return f"{table.db}.{table.name}" if table.db else table.name


def _column(col: exp.ColumnDef, st: _Statement, dialect: str) -> _Column:
    kinds = [c.args.get("kind") for c in col.args.get("constraints") or []]
    ref = next((k for k in kinds if isinstance(k, exp.Reference)), None)
    dtype = col.args.get("kind")
    # The column's own line (sqlglot counts from the statement's first line), so a citation and
    # check_change point at it rather than at the whole CREATE TABLE.
    line = col.this.meta.get("line") if isinstance(col.this, exp.Expr) else None
    if line and line <= len(st.lines):
        start = end = st.start + line - 1
        body = st.lines[line - 1]
    else:
        start, end, body = st.start, st.end, "\n".join(st.lines)
    return _Column(
        name=col.name,
        type=dtype.sql(dialect) if dtype is not None else "",
        not_null=any(isinstance(k, exp.NotNullColumnConstraint) for k in kinds),
        primary=any(isinstance(k, exp.PrimaryKeyColumnConstraint) for k in kinds),
        references=_name(ref.find(exp.Table)) if ref else "",
        file=st.file,
        start=start,
        end=end,
        body=body,
    )


def _constraint(table: _Table, node: exp.Expr) -> None:
    """A table-level PRIMARY KEY or FOREIGN KEY, from CREATE TABLE or ADD CONSTRAINT."""
    pk = node.find(exp.PrimaryKey)
    if pk is not None:
        for ident in pk.expressions:
            if ident.name in table.columns:
                table.columns[ident.name].primary = True
    fk = node.find(exp.ForeignKey)
    if fk is not None:
        target = _name(fk.args["reference"].find(exp.Table)) if fk.args.get("reference") else ""
        for ident in fk.expressions:
            if ident.name in table.columns and target:
                table.columns[ident.name].references = target


def _rename_tables(tables: dict[str, _Table], text: str) -> bool:
    """`RENAME TABLE a TO b[, c TO d]` (ClickHouse, MySQL), which sqlglot leaves as a Command."""
    match = RENAME_TABLE.match(text.strip())
    if not match:
        return True
    found = True
    for pair in match[1].split(","):
        names = re.split(r"\s+TO\s+", pair.strip(), flags=re.IGNORECASE)
        if len(names) != 2:
            return False
        old, new = (n.strip().replace("`", "").replace('"', "") for n in names)
        if old in tables:
            table = tables.pop(old)
            table.name = new
            tables[new] = table
        else:
            found = False
    return found


def apply(tables: dict[str, _Table], tree: exp.Expr, st: _Statement, dialect: str) -> bool:
    """Apply one parsed statement to the sequence's tables; False when it alters or drops a
    table the sequence does not have."""
    if isinstance(tree, exp.Create) and tree.args.get("kind") == "TABLE":
        schema = tree.this
        target = schema.this if isinstance(schema, exp.Schema) else schema
        name = _name(target if isinstance(target, exp.Table) else tree.find(exp.Table))
        if not name or (tree.args.get("exists") and name in tables):
            return bool(name)
        table = _Table(name, st.file, st.start, st.end, "\n".join(st.lines))
        for node in schema.expressions if isinstance(schema, exp.Schema) else []:
            if isinstance(node, exp.ColumnDef):
                table.columns[node.name] = _column(node, st, dialect)
        for node in schema.expressions if isinstance(schema, exp.Schema) else []:
            if isinstance(node, (exp.Constraint, exp.PrimaryKey, exp.ForeignKey)):
                _constraint(table, node)
        tables[name] = table
        return True
    if isinstance(tree, exp.Drop) and tree.args.get("kind") == "TABLE":
        names = [_name(t) for t in tree.args.get("tables") or [] if isinstance(t, exp.Table)]
        found = [n for n in names if n in tables]
        for n in found:
            del tables[n]
        return bool(found) or bool(tree.args.get("exists"))
    if isinstance(tree, exp.Alter) and tree.args.get("kind") == "TABLE":
        name = _name(tree.this)
        table = tables.get(name)
        if table is None:
            return False
        for action in tree.args.get("actions") or []:
            if isinstance(action, exp.ColumnDef):
                table.columns[action.name] = _column(action, st, dialect)
            elif isinstance(action, exp.Drop) and action.args.get("kind") == "COLUMN":
                for col in action.args.get("tables") or []:
                    table.columns.pop(col.name, None)
            elif isinstance(action, exp.RenameColumn):
                old, new = action.this.name, action.args["to"].name
                if old in table.columns:  # keeps its position among the columns
                    table.columns[old].name = new
                    table.columns = {c.name: c for c in table.columns.values()}
            elif isinstance(action, exp.AlterRename):
                new_name = _name(action.this)
                if "." not in new_name and "." in name:  # RENAME TO keeps the database
                    new_name = f"{name.split('.', 1)[0]}.{new_name}"
                del tables[name]
                table.name, name = new_name, new_name
                tables[new_name] = table
            elif isinstance(action, exp.AlterColumn) and action.args.get("dtype") is not None:
                column = table.columns.get(action.this.name)
                if column is not None:
                    column.type = action.args["dtype"].sql(dialect)
            elif isinstance(action, exp.AddConstraint):
                _constraint(table, action)
        return True
    return True  # indexes, inserts, views: not tables, nothing to apply


def _hash(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _signature(table: _Table) -> str:
    cols = []
    for c in table.columns.values():
        flags = " ".join(
            f for f in ("not null" if c.not_null else "", "primary key" if c.primary else "") if f
        )
        ref = f" -> {c.references}" if c.references else ""
        cols.append(f"{c.name} {c.type}{' ' + flags if flags else ''}{ref}".strip())
    return f"{table.name}({', '.join(cols)})"


def to_graph(tables: dict[str, _Table]) -> tuple[list[CodeSymbol], list[CodeEdge]]:
    """Symbols and edges of a sequence's final tables. The table's body is its CREATE TABLE
    text; its signature, the columns as all the sequence's statements leave them."""
    symbols: list[CodeSymbol] = []
    edges: list[CodeEdge] = []
    ids = {name: f"{t.file}#{name}" for name, t in tables.items()}
    for name, t in tables.items():
        signature = _signature(t)
        symbols.append(
            CodeSymbol(
                id=ids[name],
                qualified_name=name,
                kind="table",
                file=t.file,
                line_start=t.start,
                line_end=t.end,
                body_hash=_hash(t.body, signature),
                exported=True,
                decorators=(),
                signature=signature,
                body=t.body,
            )
        )
        for c in t.columns.values():
            col_id = f"{t.file}#{name}.{c.name}"
            col_sig = _signature(_Table(name, t.file, 0, 0, "", {c.name: c}))
            mark = pii_mark(name, c.name)
            marks = (mark,) if mark else ()
            symbols.append(
                CodeSymbol(
                    id=col_id,
                    qualified_name=f"{name}.{c.name}",
                    kind="column",
                    file=c.file,
                    line_start=c.start,
                    line_end=c.end,
                    body_hash=_hash(c.body, col_sig),
                    exported=True,
                    decorators=marks,
                    signature=col_sig,
                    body=c.body,
                    parent=ids[name],
                    decorators_text=marks,
                )
            )
            if c.references:
                edges.append(
                    CodeEdge(
                        src=col_id,
                        dst=ids.get(c.references, c.references),
                        kind="references",
                        src_file=c.file,
                        line=c.start,
                        resolved=c.references in ids,
                    )
                )
    return symbols, edges


def index_ddl(
    root: Path, uploaded: dict[str, Path] | None = None
) -> tuple[list[CodeSymbol], list[CodeEdge], dict[str, Any]]:
    """Every sequence of the repository applied in order, with the `uploaded` schema files
    (file name → local copy) merged in; the symbols, the edges and a report."""
    symbols: list[CodeSymbol] = []
    edges: list[CodeEdge] = []
    kept, skipped = sequences(root)
    paths = {f"{UPLOADED_DIR}/{name}": path for name, path in sorted((uploaded or {}).items())}
    for rel in paths:
        same = [files for files in kept if dialect_of(files[0]) == dialect_of(rel)]
        if same:
            same[-1].append(rel)
        else:
            kept.append([rel])
    report: dict[str, Any] = {"files": 0, "statements": 0, "unparsed": 0, "unresolved": 0}
    report["skipped_migrations"] = skipped
    report["uploaded"] = len(paths)
    for files in kept:
        tables: dict[str, _Table] = {}
        for rel in files:
            dialect = dialect_of(rel)
            text = (paths.get(rel) or root / rel).read_text(errors="replace")
            report["files"] += 1
            for st in statements(text, rel, dialect):
                report["statements"] += 1
                try:
                    tree = sqlglot.parse_one(st.text, read=dialect)
                except SqlglotError:
                    report["unparsed"] += 1
                    continue
                if isinstance(tree, exp.Command) and tree.name.upper() == "RENAME":
                    if not _rename_tables(tables, tree.expression.name):
                        report["unresolved"] += 1
                elif isinstance(tree, exp.Command):  # sqlglot's fallback for unsupported syntax
                    report["unparsed"] += 1
                elif not apply(tables, tree, st, dialect):
                    report["unresolved"] += 1
        s, e = to_graph(tables)
        symbols += s
        edges += e
    report["tables"] = sum(s.kind == "table" for s in symbols)
    report["columns"] = sum(s.kind == "column" for s in symbols)
    report["pii_columns"] = sum(s.kind == "column" and bool(s.decorators) for s in symbols)
    if report["files"]:
        log.info("[ddl] %s", report)
    return symbols, edges, report
