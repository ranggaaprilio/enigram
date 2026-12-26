"""Exact lookups in the code graph for agents outside Enigram (the MCP tools find_symbol, get_flow
and get_callers): stored symbols, edges and summaries, no model call. The HTTP API serves the same
data from the same functions (code_browse), per repository. Every row names its lines and commit,
so the caller can check them."""

import json
from dataclasses import asdict, dataclass
from typing import Any

from enigram.application.annotations import resolve_symbol
from enigram.application.code_browse import matching_entrypoints, symbol_view
from enigram.application.ports import AnnotationRepository, CodeGraphRepository
from enigram.domain.code import CodeSymbol, code_citation
from enigram.domain.errors import EnigramError, NotFound

RESULT_MAX_CHARS = 40_000  # of one result as the client reads it (indented JSON)
FLOW_STEPS_MAX = 40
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
