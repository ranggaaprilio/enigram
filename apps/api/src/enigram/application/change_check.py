"""check_change (MCP, and POST /check-change for CI): which verified team notes a diff would
break. The diff is mapped onto the indexed symbols by file and line, each touched symbol's body is
rebuilt as the diff leaves it, and the decision layer reads every verified note on it against that
body (`check_conflict`). Nothing is stored. Lines that differ from the indexed commit are reported
as skipped, never guessed."""

import re
from dataclasses import dataclass, field, replace

from enigram.application.budget import DAILY_SOURCE_QUERY, query_allowance
from enigram.application.conflicts import check_conflict
from enigram.application.ports import (
    AnnotationRepository,
    CodeGraphRepository,
    DecisionProvider,
    JobRepository,
)
from enigram.config import Config
from enigram.domain.budget import metered
from enigram.domain.code import CodeSymbol
from enigram.domain.errors import EnigramError, NotConfigured, RepoNotIndexed
from enigram.domain.pii import PII_PREFIX
from enigram.domain.secrets import redact

DIFF_MAX_CHARS = 200_000
MAX_NOTES = 20  # notes per call; the rest is counted in `not_checked`
# How much a change must raise P(conflict) for a note without a clear verdict to be reported. The
# same code asked twice differs by a few hundredths.
DOUBT_RISE = 0.1
MAX_TABLE_USERS = 20  # per touched table
REMOVED = "The change removes this symbol, so the note loses its target."
NO_SYMBOL = "no indexed symbol at these lines"
DRIFTED = "the lines differ from the indexed commit"
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")


@dataclass(frozen=True)
class Hunk:
    file: str  # the path before the change
    old_start: int
    lines: tuple[str, ...]  # each with its " ", "-" or "+" prefix


@dataclass(frozen=True)
class Changed:
    symbol: CodeSymbol
    body: str | None  # the body after the change; None: the change removes the symbol


@dataclass(frozen=True)
class Skipped:
    file: str
    line: int  # before the change
    symbol: str | None  # the qualified name, when the lines belong to one
    reason: str


@dataclass(frozen=True)
class NoteHit:
    note_id: int
    symbol: str  # the symbol id the note is on
    text: str
    p: float | None  # P(the note contradicts the changed code); None: not asked or no verdict
    reason: str | None


@dataclass(frozen=True)
class PiiHit:
    symbol: str  # a column symbol id the diff touches
    category: str  # what the PII rules call it (email_address, credential, ...)


@dataclass(frozen=True)
class TableUse:
    table: str  # a table symbol the diff touches (itself or one of its columns)
    symbol: str  # a symbol whose SQL reads or writes it
    kind: str  # reads_table | writes_table


@dataclass
class ChangeCheck:
    symbols: list[str] = field(default_factory=list)  # the indexed symbols the diff touches
    violations: list[NoteHit] = field(default_factory=list)
    uncertain: list[NoteHit] = field(default_factory=list)  # no clear verdict: read the note
    skipped: list[Skipped] = field(default_factory=list)  # parts of the diff that were not checked
    pii: list[PiiHit] = field(default_factory=list)  # touched columns the PII rules mark: a warning
    table_users: list[TableUse] = field(default_factory=list)  # code that uses a touched table
    checked: int = 0  # notes the decision layer read
    not_checked: int = 0  # notes over MAX_NOTES
    unsure_before: int = 0  # no clear verdict, but the indexed code raises the same doubt


def _path(line: str) -> str | None:
    """`--- a/src/x.ts` -> `src/x.ts`; None for /dev/null (a new file)."""
    path = line[4:].split("\t")[0].strip()
    if path == "/dev/null":
        return None
    return path[2:] if path[:2] in ("a/", "b/") else path


def parse_diff(diff: str) -> list[Hunk]:
    """The hunks of a unified diff that change existing files. Hunk lines are counted from the
    `@@` header, so a removed line that starts with `-- ` is not read as a file header."""
    hunks: list[Hunk] = []
    file: str | None = None
    seen = False
    start, body = 0, []
    old_left = new_left = 0
    # Only "\n" ends a line of a diff: splitlines() also cuts at a form feed or a lone "\r" inside
    # one, and the hunk's counts would then hide the lines after it.
    for line in diff.removesuffix("\n").split("\n"):
        line = line.removesuffix("\r")
        if old_left > 0 or new_left > 0:
            if line.startswith("\\"):  # "\ No newline at end of file"
                continue
            tag = line[:1] or " "  # a blank context line whose space was stripped
            if tag not in " -+":
                raise EnigramError(f"Not a unified diff: {line[:80]!r} inside a hunk")
            old_left -= tag != "+"
            new_left -= tag != "-"
            body.append(tag + line[1:])
            if old_left <= 0 and new_left <= 0 and file is not None:
                hunks.append(Hunk(file, start, tuple(body)))
        elif line.startswith("--- "):
            file = _path(line)
        elif m := _HUNK.match(line):
            seen = True
            start, body = int(m[1]), []
            old_left = int(m[2]) if m[2] is not None else 1
            new_left = int(m[3]) if m[3] is not None else 1
    if not seen:
        raise EnigramError("No hunks in the diff: pass unified diff text, as `git diff` prints it")
    return hunks


@dataclass
class _FileEdits:
    old: dict[int, str] = field(default_factory=dict)  # old line number -> its text
    deleted: set[int] = field(default_factory=set)
    inserts: dict[int, list[str]] = field(default_factory=dict)  # after this old line
    spots: list[tuple[int, set[int]]] = field(default_factory=list)  # per hunk: start, lines hit


def _edits(hunks: list[Hunk]) -> dict[str, _FileEdits]:
    out: dict[str, _FileEdits] = {}
    for h in hunks:
        e = out.setdefault(h.file, _FileEdits())
        n, spots = h.old_start, set()
        for line in h.lines:
            tag, text = line[0], line[1:]
            if tag == "+":
                e.inserts.setdefault(n - 1, []).append(text)
                spots.add(n - 1)
                continue
            e.old[n] = text
            if tag == "-":
                e.deleted.add(n)
                spots.add(n)
            n += 1
        e.spots.append((h.old_start, spots))
    return out


def _drift(symbol: CodeSymbol, body: list[str], old: dict[int, str]) -> int | None:
    """The first line of the symbol where the diff's old text is not the indexed body, else None.
    The body is the declaration's own text: its first line starts and its last line ends inside
    the file's line, so those two are compared as a part of it."""
    if len(body) != symbol.line_end - symbol.line_start + 1:
        return symbol.line_start
    for i, stored in enumerate(body):
        n = symbol.line_start + i
        if n not in old:
            continue
        edge = i in (0, len(body) - 1)
        same = stored.strip() in old[n] if edge else stored.strip() == old[n].strip()
        if not same:
            return n
    return None


def apply_hunks(
    symbols: list[CodeSymbol], hunks: list[Hunk]
) -> tuple[list[Changed], list[Skipped]]:
    """Each indexed symbol the hunks touch with its body after the change, and what could not be
    mapped: hunks outside every symbol and symbols whose lines differ from the indexed commit.
    Lines added right after a symbol's last line belong to it only when that line was replaced."""
    changed: list[Changed] = []
    skipped: list[Skipped] = []
    for file, e in _edits(hunks).items():
        covered: set[int] = set()
        for s in sorted((s for s in symbols if s.file == file), key=lambda s: s.line_start):
            lines = range(s.line_start, s.line_end + 1)
            deleted = e.deleted & set(lines)
            inserts = {
                n: e.inserts[n]
                for n in lines
                if n in e.inserts and (n != s.line_end or n in e.deleted)
            }
            if not deleted and not inserts:
                continue
            covered |= deleted | inserts.keys()
            body = s.body.split("\n")
            if (at := _drift(s, body, e.old)) is not None:
                skipped.append(Skipped(file, at, s.qualified_name, DRIFTED))
                continue
            if len(deleted) == len(lines) and not inserts:
                changed.append(Changed(s, None))
                continue
            after: list[str] = []
            for n, stored in zip(lines, body, strict=True):
                if n not in deleted:
                    after.append(stored)
                after += inserts.get(n, [])
            changed.append(Changed(s, "\n".join(after)))
        skipped += [
            Skipped(file, start, None, NO_SYMBOL) for start, spots in e.spots if not spots & covered
        ]
    return changed, skipped


async def check_change(
    decider: DecisionProvider,
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    repo_id: int,
    diff: str,
) -> ChangeCheck:
    """The verified notes on the symbols `diff` touches that the changed code contradicts, and the
    touched columns marked as PII."""
    if len(diff) > DIFF_MAX_CHARS:
        raise EnigramError(f"The diff is over {DIFF_MAX_CHARS:,} characters; send it in parts")
    hunks = parse_diff(diff)
    files = {h.file for h in hunks}
    symbols = [s for s in await graph.symbols_in_repo(repo_id) if s.file in files]
    changed, skipped = apply_hunks(symbols, hunks)
    result = ChangeCheck(symbols=[c.symbol.id for c in changed], skipped=skipped)
    result.pii = [
        PiiHit(c.symbol.id, d.removeprefix(PII_PREFIX))
        for c in changed
        for d in c.symbol.decorators
        if d.startswith(PII_PREFIX)
    ]
    touched = sorted(
        {c.symbol.id for c in changed if c.symbol.kind == "table"}
        | {c.symbol.parent for c in changed if c.symbol.kind == "column" and c.symbol.parent}
    )
    for table in touched:
        uses = await graph.edges_to(repo_id, table, ("writes_table", "reads_table"))
        result.table_users += [TableUse(table, e.src, e.kind) for e, _ in uses[:MAX_TABLE_USERS]]
    found = await notes.for_symbols(repo_id, result.symbols)
    for c in changed:
        for note in found.get(c.symbol.id, []):
            if note.status != "verified":
                continue
            if c.body is None:
                result.violations.append(NoteHit(note.id, c.symbol.id, note.text, None, REMOVED))
                continue
            if result.checked >= MAX_NOTES:
                result.not_checked += 1
                continue
            result.checked += 1
            after = replace(c.symbol, body=redact(c.body)[0])
            conflict, p, why = await check_conflict(decider, graph, repo_id, after, note.text)
            if conflict:
                result.violations.append(NoteHit(note.id, c.symbol.id, note.text, p, why))
            elif conflict is None:
                if p is not None:
                    _, old, _ = await check_conflict(decider, graph, repo_id, c.symbol, note.text)
                    if old is not None and p < old + DOUBT_RISE:
                        result.unsure_before += 1
                        continue
                result.uncertain.append(NoteHit(note.id, c.symbol.id, note.text, p, None))
    return result


async def check_repo_change(
    cfg: Config,
    store: JobRepository | None,
    decider: DecisionProvider | None,
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    diff: str,
    *,
    repo: str | None = None,
    ref: str | None = None,
    key: str | None = None,
) -> ChangeCheck:
    """`check_change` for a caller: finds the repository by URL (and ref, when it is indexed at
    several), keeps to the token caps of a query and books what the check used. No `store` (MCP
    over stdio): no caps."""
    indexed = await graph.list_repos()
    if repo is not None:
        named = [r for r in indexed if r["url"] == repo]
        if not named:
            urls = ", ".join(sorted({r["url"] for r in indexed})) or "none"
            raise RepoNotIndexed(f"{repo} is not indexed; indexed: {urls}")
        indexed = named
    found = [r for r in indexed if ref is None or (r["ref"] or None) == (ref or None)]
    if len(found) != 1:
        urls = ", ".join(sorted({r["url"] + (f"@{r['ref']}" if r["ref"] else "") for r in indexed}))
        raise EnigramError(f"pass repo (and ref): one of {urls or 'none indexed'}")
    if decider is None:
        raise NotConfigured("check_change needs the decision layer (see DECISION_PROVIDER)")
    cap = await query_allowance(store, cfg, key) if store else None
    with metered(cap, "this check") as meter:
        try:
            return await check_change(decider, graph, notes, found[0]["id"], diff)
        finally:
            if store and meter.total:
                await store.add_tokens(DAILY_SOURCE_QUERY, key, meter.total)
