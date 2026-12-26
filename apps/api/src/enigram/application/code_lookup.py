"""Exact lookups in the code graph for agents outside Enigram (the MCP tools find_symbol, get_flow,
get_callers and query_graph): stored symbols, edges and summaries, no model call. The HTTP API
serves the same data, per repository. Every row names its lines and commit, so the caller can
check them."""

import json
from dataclasses import asdict, dataclass
from typing import Any

from enigram.application.annotations import resolve_symbol
from enigram.application.code_browse import matching_entrypoints, symbol_view
from enigram.application.code_changes import symbol_changes
from enigram.application.ports import AnnotationRepository, CodeGraphRepository
from enigram.domain.annotation import ACTIVE_STATUSES
from enigram.domain.code import (
    ENTRYPOINT_KINDS,
    LINK_KINDS,
    SYMBOL_KINDS,
    CodeSymbol,
    code_citation,
)
from enigram.domain.errors import EnigramError, InvalidArgument, NotFound

RESULT_MAX_CHARS = 40_000  # of one result as the client reads it (indented JSON)
FLOW_STEPS_MAX = 40
QUERY_ROWS_MAX = 100
QUERY_DEPTH = 3  # a route, the function it calls, its query, the table
QUERY_DEPTH_MAX = 6
QUERY_VIA = ("calls", "reads_table", "writes_table")
# `orphaned` is left out: those notes point at symbols that are gone from the graph.
NOTE_FILTERS = ("verified", "needs_verification", "not_verified", "none")
TEXT_MAX_CHARS = 1200  # a summary; a signature or decorator is cut at a quarter of it


@dataclass
class SymbolInfo:
    repo: str  # URL
    ref: str | None
    symbol: str  # symbol id "<file>#<qualified name>"
    kind: str
    location: str  # file:start-end@sha
    signature: str
    decorators: list[str]
    summary: str | None


@dataclass
class SymbolMatches:
    matches: list[SymbolInfo]
    total: int
    truncated: bool  # more matches than returned


@dataclass
class FlowStep:
    symbol: str
    location: str
    summary: str | None


@dataclass
class Flow:
    repo: str
    ref: str | None
    route: str  # "GET /users/:id", or the name of a job, command, page, ...
    kind: str  # http_route | cli_main | ...
    symbol: str  # where it starts
    location: str
    flow: str | None  # the stored summary of the whole flow; None: not summarized
    steps: list[FlowStep]  # what `symbol` calls in the repository, in call order
    external: list[str]  # what it calls outside the repository
    notes: int  # team notes on `symbol`; read them with get_annotations
    truncated: bool  # more steps or external calls than returned


@dataclass
class Flows:
    flows: list[Flow]
    total: int
    truncated: bool  # more entry points match than returned


@dataclass
class Caller:
    symbol: str
    kind: str
    location: str


@dataclass
class Callers:
    repo: str
    ref: str | None
    symbol: str  # the symbol the name resolved to
    location: str
    callers: list[Caller]  # by file and line; direct callers only
    total: int
    truncated: bool  # more callers than returned


@dataclass(frozen=True)
class GraphQuery:
    """The filters of query_graph; a symbol must pass every one given."""

    kind: str | None = None  # SYMBOL_KINDS
    name: str | None = None  # part of the qualified name, `*` for any text; so file and route
    file: str | None = None
    entrypoint: str | None = None  # ENTRYPOINT_KINDS, or "any"
    route: str | None = None
    reaches: str | None = None  # a symbol id or qualified name
    reached_from: str | None = None
    via: tuple[str, ...] = QUERY_VIA  # LINK_KINDS
    depth: int = QUERY_DEPTH
    note: str | None = None  # NOTE_FILTERS


@dataclass
class GraphMatch:
    repo: str
    ref: str | None
    symbol: str
    kind: str
    location: str
    routes: list[str]  # the entry points that start in it


@dataclass
class GraphMatches:
    matches: list[GraphMatch]  # by file and line
    total: int
    truncated: bool  # more matches than returned


@dataclass
class RefChange:
    symbol: str
    kind: str
    change: str  # added | removed | changed
    location: str  # in the new index; of a removed symbol, in the old one
    routes: list[str]  # the entry points that start in it


@dataclass
class RefDiff:
    repo: str
    from_ref: str | None
    from_sha: str
    to_ref: str | None
    to_sha: str
    changes: list[RefChange]  # by symbol id, so by file
    added: int
    removed: int
    changed: int
    truncated: bool  # more changes than returned


def _clip(text: str, limit: int = TEXT_MAX_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _fit[T](rows: list[T]) -> list[T]:
    """The first rows that together stay under RESULT_MAX_CHARS."""
    used = 0
    for i, row in enumerate(rows):
        # Two more levels of indentation than the row alone.
        text = json.dumps(asdict(row), indent=2, ensure_ascii=False)
        used += len(text) + 4 * (text.count("\n") + 1)
        if used > RESULT_MAX_CHARS:
            return rows[:i]
    return rows


async def find_symbols(
    graph: CodeGraphRepository, repos: list[dict[str, Any]], name: str
) -> SymbolMatches:
    """The symbols with this qualified name, else those whose name ends in ".<name>"."""
    name = name.strip()
    found: list[tuple[dict[str, Any], CodeSymbol]] = []
    for r in repos:
        found += [(r, s) for s in await graph.find_symbols(r["id"], [name])]
    found = [(r, s) for r, s in found if s.qualified_name == name] or found
    if not found:
        raise NotFound(
            f"No symbol {name!r} in the indexed repositories",
            fix="Pass a whole name (logout, AuthService.logout), or ask query_knowledge_base.",
        )
    rows = []
    for r in repos:
        symbols = [s for owner, s in found if owner is r]
        summaries = await graph.summaries(r["id"], [s.id for s in symbols]) if symbols else {}
        for s in symbols:
            summary = summaries.get(f"{s.id}:symbol")
            rows.append(
                SymbolInfo(
                    repo=r["url"],
                    ref=r["ref"],
                    symbol=s.id,
                    kind=s.kind,
                    location=code_citation(s, r["indexed_sha"]),
                    signature=_clip(s.signature, TEXT_MAX_CHARS // 4),
                    decorators=[_clip(d, TEXT_MAX_CHARS // 4) for d in s.decorators_text],
                    summary=_clip(summary.text) if summary else None,
                )
            )
    kept = _fit(rows)
    return SymbolMatches(kept, len(rows), len(kept) < len(rows))


async def find_flows(
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    repos: list[dict[str, Any]],
    route: str,
) -> Flows:
    """The entry points `route` names, each with its flow summary and first level of calls."""
    entries = [(r, *found) for r in repos for found in await matching_entrypoints(graph, r, route)]
    if not entries:
        raise NotFound(
            f"No entry point matches {route!r}",
            fix="Pass a verb and path (GET /users/:id), or use find_symbol for a function.",
        )
    flows: list[Flow] = []
    for r, entry, symbol in entries:
        view = await symbol_view(graph, notes, r, symbol.id)
        sha12 = r["indexed_sha"][:12]
        steps = [
            FlowStep(
                symbol=s["id"],
                location=f"{s['file']}:{s['line_start']}-{s['line_end']}@{sha12}",
                summary=_clip(s["summary"], TEXT_MAX_CHARS // 4) if s["summary"] else None,
            )
            for s in view["steps"]
        ]
        flow = view["summary"]["flow"]
        flows.append(
            Flow(
                repo=r["url"],
                ref=r["ref"],
                route=entry.route,
                kind=entry.kind,
                symbol=symbol.id,
                location=view["location"],
                flow=_clip(flow) if flow else None,
                steps=steps[:FLOW_STEPS_MAX],
                external=view["external"][:FLOW_STEPS_MAX],
                notes=len(view["notes"]),
                truncated=max(len(steps), len(view["external"])) > FLOW_STEPS_MAX,
            )
        )
        if len(_fit(flows)) < len(flows):  # full: do not read the rest
            flows.pop()
            break
    return Flows(flows, len(entries), len(flows) < len(entries))


async def find_callers(
    graph: CodeGraphRepository, repos: list[dict[str, Any]], symbol: str
) -> Callers:
    """The direct callers of one symbol (a symbol id or a qualified name)."""
    found = []
    for r in repos:
        try:
            found.append((r, await resolve_symbol(graph, r["id"], symbol.strip())))
        except NotFound:
            continue
    if not found:
        raise NotFound(
            f"No symbol {symbol!r} in the indexed repositories",
            fix="Look the name up with find_symbol first.",
        )
    if len(found) > 1:
        names = ", ".join(r["url"] + (f"@{r['ref']}" if r["ref"] else "") for r, _ in found)
        raise EnigramError(f"{symbol!r} is in several repositories ({names}); pass repo (and ref)")
    r, target = found[0]
    rows = [
        Caller(s.id, s.kind, code_citation(s, r["indexed_sha"]))
        for s in await graph.callers(r["id"], target.id)
    ]
    kept = _fit(rows)
    return Callers(
        repo=r["url"],
        ref=r["ref"],
        symbol=target.id,
        location=code_citation(target, r["indexed_sha"]),
        callers=kept,
        total=len(rows),
        truncated=len(kept) < len(rows),
    )


def _check(query: GraphQuery) -> None:
    for label, value, allowed in (
        ("kind", query.kind, SYMBOL_KINDS),
        ("entrypoint", query.entrypoint, ("any", *ENTRYPOINT_KINDS)),
        ("note", query.note, NOTE_FILTERS),
        *(("via", kind, LINK_KINDS) for kind in query.via),
    ):
        if value is not None and value not in allowed:
            raise InvalidArgument(f"{label} {value!r} is not one of: {', '.join(allowed)}")
    if not 1 <= query.depth <= QUERY_DEPTH_MAX:
        raise InvalidArgument(
            f"depth must be 1 to {QUERY_DEPTH_MAX}, not {query.depth}",
            fix="Start a second query from a symbol of the first one's result.",
        )


async def _reach(
    graph: CodeGraphRepository, repo_id: int, start: str, query: GraphQuery, *, into: bool
) -> set[str]:
    """Every symbol at most `depth` edges from `start`, without `start`."""
    seen = {start}
    frontier = {start}
    for _ in range(query.depth):
        found = await graph.neighbours(repo_id, list(frontier), query.via, into=into)
        frontier = found - seen
        if not frontier:
            break
        seen |= frontier
    return seen - {start}


async def query_graph(
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    repos: list[dict[str, Any]],
    query: GraphQuery,
) -> GraphMatches:
    """The symbols that pass every filter of `query`; a repository without the symbol that
    `reaches` or `reached_from` names has none."""
    _check(query)
    rows: list[GraphMatch] = []
    total = 0
    searched = False
    for r in repos:
        within: list[set[str]] = []
        try:
            for name, into in ((query.reaches, True), (query.reached_from, False)):
                if name:
                    start = await resolve_symbol(graph, r["id"], name.strip())
                    within.append(await _reach(graph, r["id"], start.id, query, into=into))
        except NotFound:
            continue
        searched = True
        without = None
        if query.note in ("verified", "needs_verification"):
            within.append(set(await notes.count_by_symbol(r["id"], (query.note,))))
        elif query.note:
            having = ACTIVE_STATUSES if query.note == "none" else ("verified",)
            without = set(await notes.count_by_symbol(r["id"], having))
        found, count = await graph.query_symbols(
            r["id"],
            kind=query.kind,
            name=query.name,
            file=query.file,
            entrypoint=query.entrypoint,
            route=query.route,
            among=set.intersection(*within) if within else None,
            without=without,
            limit=QUERY_ROWS_MAX,
        )
        total += count
        rows += [
            GraphMatch(r["url"], r["ref"], s.id, s.kind, code_citation(s, r["indexed_sha"]), routes)
            for s, routes in found
        ]
    if not searched and (names := [n for n in (query.reaches, query.reached_from) if n]):
        raise NotFound(
            f"No indexed repository has {' and '.join(map(repr, names))}",
            fix="Look the name up with find_symbol first.",
        )
    kept = _fit(rows[:QUERY_ROWS_MAX])
    return GraphMatches(kept, total, len(kept) < total)


async def compare_indexes(
    graph: CodeGraphRepository, old: dict[str, Any], new: dict[str, Any], file: str | None = None
) -> RefDiff:
    """The symbols whose code differs between two indexes of a repository, by body hash: a
    symbol that only moved within its file is not a change, one in a renamed file is removed and
    added. `file` keeps the paths that contain it."""
    before = {s.id: s for s in await graph.symbols_in_repo(old["id"])}
    after = {s.id: s for s in await graph.symbols_in_repo(new["id"])}
    routes: dict[str, set[str]] = {}
    for r in (old, new):
        for entry, symbol in await graph.entrypoints(r["id"]):
            routes.setdefault(symbol.id, set()).add(entry.route)
    counts = {"added": 0, "removed": 0, "changed": 0}
    rows = []
    hashes = {i: s.body_hash for i, s in before.items()}
    for i, was, now in symbol_changes(hashes, list(after.values())):
        symbol, sha = (
            (before[i], old["indexed_sha"]) if now is None else (after[i], new["indexed_sha"])
        )
        if file and file.lower() not in symbol.file.lower():
            continue
        change = "added" if was is None else "removed" if now is None else "changed"
        counts[change] += 1
        location = code_citation(symbol, sha)
        rows.append(RefChange(i, symbol.kind, change, location, sorted(routes.get(i, ()))))
    kept = _fit(rows)
    return RefDiff(
        repo=new["url"],
        from_ref=old["ref"],
        from_sha=old["indexed_sha"],
        to_ref=new["ref"],
        to_sha=new["indexed_sha"],
        changes=kept,
        **counts,
        truncated=len(kept) < len(rows),
    )
