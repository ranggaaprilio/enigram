"""MCP server exposing the knowledge base to agents over stdio, or over HTTP when mounted by the
API (`http_api.py`), which supplies its own knowledge engine and job store."""

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, InputRequiredResult, TextContent, ToolAnnotations
from pydantic import Field

from enigram.adapters.driving.workspaces import WORKSPACE_HEADER
from enigram.application.annotations import Proposal, resolve_symbol
from enigram.application.annotations import propose_annotation as propose_note
from enigram.application.audit import record
from enigram.application.budget import query_allowance
from enigram.application.change_check import ChangeCheck
from enigram.application.change_check import check_change as check_diff
from enigram.application.changes_feed import changes_since
from enigram.application.code_agent import answer_with_agent, repo_name
from enigram.application.code_lookup import (
    QUERY_DEPTH,
    QUERY_DEPTH_MAX,
    QUERY_VIA,
    Callers,
    Flows,
    GraphMatches,
    GraphQuery,
    RefDiff,
    SymbolMatches,
    compare_indexes,
    find_callers,
    find_flows,
    find_symbols,
)
from enigram.application.code_lookup import (
    query_graph as query_code_graph,
)
from enigram.application.doc_conflicts import conflicts_view
from enigram.application.documents import documents_overview
from enigram.application.memory import delete_memory as forget_memory
from enigram.application.ports import (
    AnnotationRepository,
    AuditLog,
    CodeEmbedder,
    CodeGraphRepository,
    ConflictRepository,
    DecisionProvider,
    Deps,
    IndexState,
    JobRepository,
    KnowledgeEngine,
    MemoryRepository,
    TermRepository,
)
from enigram.application.querying import answer_question
from enigram.application.readiness import readiness
from enigram.application.routing import answer_routed, resolve_scope, scope_mode
from enigram.application.verification import verification_counts, verification_view
from enigram.bootstrap import build_deps
from enigram.config import Config
from enigram.domain.access import OPEN, Caller, at_least
from enigram.domain.annotation import (
    ANNOTATION_MAX_CHARS,
    QUESTION_MAX_CHARS,
    Annotation,
    note_line,
)
from enigram.domain.answer import QUERY_MODE, ContextChunk, Source
from enigram.domain.audit import ANONYMOUS
from enigram.domain.budget import BudgetExceeded, metered
from enigram.domain.code import ENTRYPOINT_KINDS, LINK_KINDS, SYMBOL_KINDS
from enigram.domain.errors import (
    EnigramError,
    InvalidArgument,
    NotConfigured,
    NotFound,
    RepoNotIndexed,
    RoleTooLow,
    WorkspaceNotFound,
)
from enigram.domain.memory import MEMORY_MAX_CHARS, MEMORY_SEARCH_MAX
from enigram.domain.term import Term

log = logging.getLogger(__name__)


def _refusal(e: EnigramError, status: str = "") -> ToolError:
    """The tool error of `e`, which `_Server` reads the code from."""
    refused = ToolError(f"{status}{e}")
    refused.__cause__ = e
    return refused


class _Server(MCPServer):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        """A refusal is the message as before, then a second text block with its code and fix.
        Not `structured_content`: the TypeScript SDK checks that against the tool's output schema
        even on an error, and would report a protocol error instead."""
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as e:
            refused = e.__cause__  # the SDK wraps a tool's ToolError in one naming the tool
            cause = refused.__cause__ if isinstance(refused, ToolError) else None
            if not isinstance(cause, EnigramError):
                raise
            log.info("[mcp] %s refused (%s): %r", name, cause.code, str(cause))
            extra = json.dumps({"code": cause.code, "fix": cause.fix}, ensure_ascii=False)
            return CallToolResult(
                content=[TextContent(type="text", text=text) for text in (str(e), extra)],
                is_error=True,
            )


@dataclass
class AppContext:
    engine: KnowledgeEngine
    store: JobRepository | None = None  # set over HTTP: queries are logged, jobs show in documents
    memory: MemoryRepository | None = None  # set over HTTP: memories belong to an API key
    audit: AuditLog | None = None  # set over HTTP, as memory
    code_graph: CodeGraphRepository | None = None  # needs Postgres
    notes: AnnotationRepository | None = None  # needs Postgres
    decider: DecisionProvider | None = None  # the abstain guard and the route; None skips them
    code_embedder: CodeEmbedder | None = None  # search_code's semantic channel; None = full text
    conflicts: ConflictRepository | None = None  # docs-vs-code results; needs postgres
    index_state: IndexState | None = None  # the document manifest; None = opened on use
    terms: TermRepository | None = None  # the glossary; None = opened on use (needs `store`)
    cfg: Config | None = None  # this workspace's; None = the server's
    deps: Deps | None = None
    # Over HTTP: the adapters of another workspace, and the names of all. None on stdio, which
    # serves only WORKSPACE.
    open_workspace: Callable[[str], Awaitable["AppContext"]] | None = None
    workspace_names: Callable[[], Awaitable[list[str]]] | None = None


@dataclass
class AgentAnswer:
    answer: str  # Markdown, ends with "### References" using the [n] of `sources`
    sources: list[Source]
    found: bool  # false: the indexed documents do not answer the question
    # Retrieved chunks, only with include_context: the full graph context is ~20k tokens.
    context: list[ContextChunk] = field(default_factory=list)
    # With VERIFY_BADGES: how many cited sentences the cited text supports ("verified" of
    # "checked") and how many sentences cite nothing ("unsupported"). None: not verified.
    verification: dict[str, int] | None = None


@dataclass
class WorkspaceInfo:
    name: str
    role: str  # viewer | contributor | maintainer | admin
    current: bool  # the one tools use without a `workspace` argument


@dataclass
class DocumentInfo:
    book: str
    title: str | None
    status: str | None  # indexed | parsed | failed, or queued | running while a job is active
    pages: int | None


@dataclass
class MemoryAdded:
    id: int
    created_at: str  # ISO 8601


@dataclass
class MemoryHit:
    id: int
    text: str
    score: float  # cosine similarity: 1 = same meaning
    created_at: str


@dataclass
class MemoryResults:
    memories: list[MemoryHit]  # best first
    embed_secs: float
    search_secs: float


@dataclass
class SymbolChange:
    symbol: str  # symbol id "<file>#<qualified name>"
    change: str  # added | removed | changed
    sha: str  # the indexed commit that recorded it
    at: str  # ISO 8601


@dataclass
class RepoChanges:
    repo: str  # URL
    ref: str | None
    indexed_sha: str
    changes: list[SymbolChange]  # oldest first
    truncated: bool  # more changes than returned
    error: str | None  # e.g. the commit was never indexed for this repository


@dataclass
class NoteEvent:
    note: int
    target: str
    action: str  # flagged | orphaned | relinked | verified | rejected | conflict | conflict_*
    actor: str
    at: str
    status: str  # the note's status now
    reason: str | None


@dataclass
class ChangesSince:
    since: str
    repos: list[RepoChanges]
    notes: list[NoteEvent]
    notes_truncated: bool  # more note events than returned


@dataclass
class NoteInfo:
    id: int
    target: str
    repo: str | None  # URL, symbol notes only
    status: str  # verified | needs_verification | orphaned | proposed
    reason: str | None
    conflict: bool  # marked as contradicting the code
    text: str
    owner: str
    verified_by: str | None
    verified_at: str | None
    verify_by: str | None
    via: str  # api | mcp (an agent proposal)
    note_type: str  # business_rule | expected_behavior | known_issue | technical
    line: str  # how answers cite it


@dataclass
class TermLinkInfo:
    kind: str  # symbol | document
    ref: str  # a symbol id (file#qualified_name) or a document name
    repo: str | None  # URL, symbol links only
    method: str  # human | name_match | llm_pick: how the link was made, most trusted first


@dataclass
class TermInfo:
    name: str
    description: str
    synonyms: list[str]
    status: str  # verified | proposed (a draft no person has checked yet)
    links: list[TermLinkInfo]


@dataclass
class Proposed:
    id: int
    status: str
    target: str
    repo: str | None


@dataclass
class ConflictSymbol:
    symbol: str
    location: str  # file:start-end@sha, "" when the symbol is gone
    entity: str  # the knowledge-graph entity from the documents that led to this symbol
    p: float  # P(the document contradicts this code)
    provider: str


@dataclass
class DocConflict:
    """One passage of a document and the code it may contradict."""

    repo: str
    ref: str | None
    chunk_ids: list[str]
    doc_excerpt: str
    p: float  # the highest of `symbols`
    entities: list[str]
    symbols: list[ConflictSymbol]  # highest p first


@dataclass
class ConflictRun:
    repo: str
    ref: str | None
    sha: str  # the indexed commit detection ran on
    at: str
    conflicts: int


@dataclass
class Conflicts:
    notes: list[NoteInfo]
    documents: list[DocConflict]
    runs: list[ConflictRun]  # empty: detection never ran


@dataclass
class RepoReadiness:
    repo: str  # URL
    ref: str | None
    indexed_sha: str
    indexed_at: str | None
    flows: int | None  # flow summaries; none: questions about what a flow does are weaker
    embeddings: int | None  # embedded texts; none: code search is full text only
    remote: str  # current | behind | unreachable | unchecked


@dataclass
class Readiness:
    ready: bool  # false: every answer will be empty until the blockers are fixed
    blockers: list[str]
    warnings: list[str]  # answers may be weaker or missing for these
    repos: list[RepoReadiness]
    documents: dict[str, int]  # documents by status: indexed, failed, queued, running, ...
    decision_layer: bool


INSTRUCTIONS = (
    "Call check_readiness before your first question in a workspace, and again when an answer "
    "comes back empty or not found: an empty answer is more often a workspace that is not set "
    "up (nothing indexed, no summaries) than a question the sources cannot answer."
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _note_info(n: Annotation, urls: dict[int, str]) -> NoteInfo:
    return NoteInfo(
        id=n.id,
        target=n.target_ref,
        repo=urls.get(n.repo_id) if n.repo_id is not None else None,
        status=n.status,
        reason=n.reason,
        conflict=n.conflict,
        text=n.text,
        owner=n.owner,
        verified_by=n.verified_by,
        verified_at=_iso(n.verified_at),
        verify_by=_iso(n.verify_by),
        via=n.via,
        note_type=n.note_type,
        line=note_line(n, full=True),
    )


def _api_key(ctx: Context[AppContext]) -> str | None:
    """The key name the API's auth middleware put on the HTTP request; None on stdio."""
    return getattr(getattr(ctx.request_context.request, "state", None), "api_key", None)


def _caller(ctx: Context[AppContext]) -> Caller:
    """The caller the API's auth middleware put on the HTTP request; OPEN (everyone acts as
    admin) on stdio and without keys."""
    return getattr(getattr(ctx.request_context.request, "state", None), "caller", OPEN)


def _connection_workspace(ctx: Context[AppContext]) -> str | None:
    """The workspace of the connection: /mcp/w/<ws> or the X-Enigram-Workspace header."""
    request = ctx.request_context.request
    headers = getattr(request, "headers", None)
    return (headers.get(WORKSPACE_HEADER, "").strip() or None) if headers else None


def create_server(
    cfg: Config,
    lifespan: Callable[[MCPServer], AbstractAsyncContextManager[AppContext]] | None = None,
    deps: Deps | None = None,
) -> MCPServer:
    deps = deps or build_deps(cfg)

    @asynccontextmanager
    async def open_index(server: MCPServer) -> AsyncIterator[AppContext]:
        async with deps.open_engine() as engine:
            decider = deps.decider()
            store = await deps.open_store()  # only for the code graph: stdio logs no queries
            try:
                code_graph = await deps.new_code_graph(store)
                yield AppContext(
                    engine=engine,
                    code_graph=code_graph,
                    notes=await deps.new_annotations(store),
                    decider=decider,
                    code_embedder=deps.code_embedder(),
                    conflicts=await deps.new_conflicts(store),  # after the code graph (FK)
                    index_state=await deps.new_index_state(store),
                    terms=await deps.new_terms(store),
                )
            finally:
                await store.close()

    mcp = _Server("enigram", instructions=INSTRUCTIONS, lifespan=lifespan or open_index)

    async def _open(ctx: Context[AppContext], workspace: str | None, minimum: str) -> AppContext:
        """The adapters of the workspace a tool call uses (its argument, else the connection's,
        else the key's default, else the server's), after the role check of plans/rbac.md: 404
        for a workspace the caller is no member of, as for one that does not exist."""
        app = ctx.request_context.lifespan_context
        caller = _caller(ctx)
        name = caller.workspace_for(workspace or _connection_workspace(ctx), cfg.workspace)
        role = caller.role_in(name)
        if role is None:
            raise _refusal(WorkspaceNotFound(f"No workspace {name!r}"), "404: ")
        if not at_least(role, minimum):
            low = RoleTooLow(f"needs the {minimum} role in workspace {name} (yours: {role})")
            raise _refusal(low, "403: ")
        if app.open_workspace is None:
            if name != cfg.workspace:
                other = f"No workspace {name!r}; this server serves {cfg.workspace}"
                raise _refusal(WorkspaceNotFound(other), "404: ")
        else:
            try:
                app = await app.open_workspace(name)
            except NotFound as e:
                raise _refusal(e, "404: ") from e
        return replace(app, cfg=app.cfg or cfg, deps=app.deps or deps)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def list_workspaces(ctx: Context[AppContext]) -> list[WorkspaceInfo]:
        """The workspaces you can use, with your role in each. Every other tool takes a
        `workspace` argument; without it, `current` is used (the connection's: /mcp/w/<ws> or
        the X-Enigram-Workspace header, else your key's default)."""
        app = ctx.request_context.lifespan_context
        caller = _caller(ctx)
        names = await app.workspace_names() if app.workspace_names else [cfg.workspace]
        current = caller.workspace_for(_connection_workspace(ctx), cfg.workspace)
        return [
            WorkspaceInfo(name, caller.role_in(name) or "", name == current)
            for name in caller.workspaces(names)
        ]

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def query_knowledge_base(
        question: Annotated[str, Field(description="A full natural-language question in English.")],
        ctx: Context[AppContext],
        include_context: Annotated[
            bool, Field(description="Also return the retrieved text chunks (large).")
        ] = False,
        scope: Annotated[
            Literal["auto", "docs", "code"],
            Field(
                description="auto (default) = the router picks; docs = the indexed documents; "
                "code = the indexed repositories."
            ),
        ] = "auto",
        repo: Annotated[
            str | None,
            Field(description="The repository URL to ask about (makes auto a code question)."),
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> AgentAnswer:
        """Answer a question from the indexed documents (GraphRAG: knowledge graph + vector
        search), citing sources as [n] (`sources` maps each n to title, section and pages), or
        from the indexed TypeScript/JavaScript repositories (an agent that reads the code graph and
        the source), citing `path:start-end@sha` inline. By default (scope="auto") a router picks
        the source, or answers from both under two headings when unsure; pass scope="docs" or
        "code" to force one. Ask one specific question per call."""
        app = await _open(ctx, workspace, "viewer")
        key = _api_key(ctx)
        cap = None
        if app.store:  # over HTTP: the daily and per-key caps; stdio is the owner's own run
            try:
                cap = await query_allowance(app.store, app.cfg, key)
            except BudgetExceeded as e:
                raise _refusal(e, "429: ") from e
        with metered(cap, "this query") as meter:
            try:
                if resolve_scope(scope, repo) == "code" and app.code_graph is None:
                    raise NotConfigured("Code questions need Postgres and an indexed repository")
                graph = app.code_graph

                async def repo_names() -> list[str]:
                    repos = await graph.list_repos() if graph else []
                    return [repo_name(r, app.cfg.repo_hosts) for r in repos]

                result = await answer_routed(
                    question,
                    scope=scope,
                    repo=repo,
                    decider=app.decider,
                    repo_names=repo_names,
                    ask_code=lambda: answer_with_agent(
                        app.cfg,
                        app.deps.generator(),
                        graph,
                        question,
                        repo_url=repo,
                        model=app.cfg.llm_model,
                        notes=app.notes,
                        decider=app.decider,
                        embedder=app.code_embedder,
                    ),
                    ask_docs=lambda: answer_question(
                        app.engine,
                        question,
                        notes=app.notes,
                        decider=app.decider,
                        verify=app.cfg.verify_answers,
                    ),
                )
            except EnigramError as e:
                if app.store:
                    mode = scope_mode(scope, repo, QUERY_MODE)
                    await app.store.log_query("mcp", question, mode, error=str(e), api_key=key)
                raise _refusal(e, "429: " if isinstance(e, BudgetExceeded) else "") from e
            finally:
                if app.store and meter.total:
                    await app.store.add_tokens("query", key, meter.total)
        if app.store:
            await app.store.log_query("mcp", question, result.mode, result=result, api_key=key)
        return AgentAnswer(
            answer=result.answer,
            sources=result.sources,
            found=result.found,
            context=result.chunks if include_context else [],
            verification=verification_counts(
                verification_view(result.answer, result.extra, app.cfg.verify_badges)
            ),
        )

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def list_documents(
        ctx: Context[AppContext],
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> list[DocumentInfo]:
        """List the documents in the knowledge base with their indexing status (indexed,
        queued, running, failed). Use it to see what can be asked about."""
        app = await _open(ctx, workspace, "viewer")
        state = app.index_state or await (app.deps or deps).new_index_state(app.store)
        docs = await documents_overview(state, app.store)
        return [DocumentInfo(d["book"], d["title"], d["status"], d["pages"]) for d in docs]

    def memory_of(app: AppContext) -> MemoryRepository:
        memory = app.memory
        if memory is None:
            raise _refusal(
                NotConfigured("Memory needs the HTTP server (enigram api); stdio has no store")
            )
        return memory

    @mcp.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        )
    )
    async def add_memory(
        text: Annotated[
            str,
            Field(description=f"One self-contained note, at most {MEMORY_MAX_CHARS} characters."),
        ],
        ctx: Context[AppContext],
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> MemoryAdded:
        """Save a note to recall later with search_memory. Notes are private to your API key
        and are not part of the knowledge base that query_knowledge_base answers from."""
        app = await _open(ctx, workspace, "contributor")
        try:
            memory_id, created_at = await memory_of(app).add(text, _api_key(ctx))
        except EnigramError as e:
            raise _refusal(e) from e
        return MemoryAdded(memory_id, created_at.isoformat())

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def search_memory(
        query: Annotated[str, Field(description="What to recall, in words.")],
        ctx: Context[AppContext],
        limit: Annotated[
            int, Field(ge=1, le=MEMORY_SEARCH_MAX, description="Most notes to return.")
        ] = 5,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> MemoryResults:
        """Find your saved notes closest in meaning to `query`, best first, each with a
        similarity score (1 = same meaning). Only notes added with your API key are searched."""
        app = await _open(ctx, workspace, "contributor")
        try:
            found = await memory_of(app).search(query, _api_key(ctx), limit)
        except EnigramError as e:
            raise _refusal(e) from e
        return MemoryResults(
            memories=[
                MemoryHit(m.id, m.text, round(m.score, 4), m.created_at.isoformat())
                for m in found.memories
            ],
            embed_secs=found.embed_secs,
            search_secs=found.search_secs,
        )

    @mcp.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    async def delete_memory(
        memory_id: Annotated[int, Field(description="The id add_memory or search_memory gave.")],
        ctx: Context[AppContext],
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> str:
        """Delete one of your saved notes, for good (a wrong one, or one with something that
        should not be kept). A note proposed from it stays."""
        app = await _open(ctx, workspace, "contributor")
        role = _caller(ctx).role_in(app.cfg.workspace) or "contributor"
        try:
            await forget_memory(memory_of(app), memory_id, _api_key(ctx), role)
        except EnigramError as e:
            raise _refusal(e) from e
        if app.audit is not None:
            actor = _api_key(ctx) or ANONYMOUS
            await record(app.audit, app.cfg.workspace, actor, "memory.delete", str(memory_id))
        return f"Deleted memory {memory_id}"

    async def _repos(
        app: AppContext, repo: str | None, *, snapshots: bool = False
    ) -> list[dict[str, Any]]:
        """The indexed repositories, or those with URL `repo` (every ref)."""
        if app.code_graph is None:
            raise _refusal(NotConfigured("This needs Postgres and an indexed repository"))
        repos = await app.code_graph.list_repos(snapshots=snapshots)
        if repo is None:
            return repos
        picked = [r for r in repos if r["url"] == repo]
        if not picked:
            urls = ", ".join(sorted({r["url"] for r in repos})) or "none"
            raise _refusal(RepoNotIndexed(f"{repo} is not indexed; indexed: {urls}"))
        return picked

    def notes_of(app: AppContext) -> AnnotationRepository:
        if app.notes is None:
            raise _refusal(NotConfigured("Annotations need Postgres"))
        return app.notes

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def what_changed_since(
        since: Annotated[
            str,
            Field(description="An ISO date (2026-10-20) or date-time, or an indexed commit SHA."),
        ],
        ctx: Context[AppContext],
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> ChangesSince:
        """What changed in the indexed code since a date or commit: the symbols added, removed
        or changed per repository (oldest first, at most 200), and the team notes flagged,
        orphaned, verified or marked as conflicting since then. Call it at the start of a task
        to know which earlier knowledge (yours or the answers you got) may be stale. A commit
        works only if it was indexed; otherwise pass a date."""
        app = await _open(ctx, workspace, "viewer")
        repos = await _repos(app, repo)
        try:
            result = await changes_since(app.code_graph, app.notes, repos, since)
        except EnigramError as e:
            raise _refusal(e) from e
        return ChangesSince(
            since=result["since"],
            repos=[
                RepoChanges(
                    repo=r["repo"],
                    ref=r["ref"],
                    indexed_sha=r["indexed_sha"],
                    changes=[
                        SymbolChange(c["symbol"], c["change"], c["sha"], c["at"].isoformat())
                        for c in r["changes"]
                    ],
                    truncated=r["truncated"],
                    error=r["error"],
                )
                for r in result["repos"]
            ],
            notes=[
                NoteEvent(
                    n["note"],
                    n["target"],
                    n["action"],
                    n["actor"],
                    n["at"].isoformat(),
                    n["status"],
                    n["reason"],
                )
                for n in result["notes"]
            ],
            notes_truncated=result["notes_truncated"],
        )

    async def _repos_at(app: AppContext, repo: str | None, ref: str | None) -> list[dict[str, Any]]:
        repos = await _repos(app, repo, snapshots=ref is not None)
        if ref is None:
            return repos
        picked = [r for r in repos if r["ref"] == ref]
        if not picked:
            refs = ", ".join(sorted({r["ref"] or "default branch" for r in repos})) or "none"
            raise _refusal(RepoNotIndexed(f"ref {ref} is not indexed; indexed: {refs}"))
        return picked

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def find_symbol(
        name: Annotated[
            str, Field(description="A name (logout) or qualified name (AuthService.logout).")
        ],
        ctx: Context[AppContext],
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        ref: Annotated[
            str | None, Field(description="Only this indexed branch or tag, or a snapshot of one.")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> SymbolMatches:
        """Where a function, class, table or other code symbol is defined: its signature,
        decorators, stored summary and `file:start-end@sha`. Matches whole names, not parts.
        Read from the code graph, so fast and free: use it, get_callers and get_flow when you
        know the name or route, and query_knowledge_base when you have a question."""
        app = await _open(ctx, workspace, "viewer")
        try:
            return await find_symbols(app.code_graph, await _repos_at(app, repo, ref), name)
        except EnigramError as e:
            raise _refusal(e) from e

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def get_flow(
        route: Annotated[
            str,
            Field(description="A verb and path (GET /users/:id), or a job's or command's name."),
        ],
        ctx: Context[AppContext],
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        ref: Annotated[
            str | None, Field(description="Only this indexed branch or tag, or a snapshot of one.")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> Flows:
        """What happens when an entry point runs: the function it starts in, the stored summary of
        its flow (null when none was made), and the functions it calls directly, in call order,
        each with `file:start-end@sha`. For a deeper step, pass its symbol to find_symbol."""
        app = await _open(ctx, workspace, "viewer")
        notes = notes_of(app)
        try:
            return await find_flows(app.code_graph, notes, await _repos_at(app, repo, ref), route)
        except EnigramError as e:
            raise _refusal(e) from e

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def get_callers(
        symbol: Annotated[
            str,
            Field(description="A qualified name (AuthService.logout) or a symbol id (file#name)."),
        ],
        ctx: Context[AppContext],
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        ref: Annotated[
            str | None, Field(description="Only this indexed branch or tag, or a snapshot of one.")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> Callers:
        """Which code calls a symbol directly: check it before you change one. Calls through an
        interface count. The graph holds the calls it could resolve, so an empty list is not
        proof that nothing calls it (dynamic calls, other repositories)."""
        app = await _open(ctx, workspace, "viewer")
        try:
            return await find_callers(app.code_graph, await _repos_at(app, repo, ref), symbol)
        except EnigramError as e:
            raise _refusal(e) from e

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def query_graph(
        ctx: Context[AppContext],
        kind: Annotated[
            str | None, Field(description=f"The symbol's kind: {', '.join(SYMBOL_KINDS)}.")
        ] = None,
        name: Annotated[
            str | None,
            Field(description="Part of the qualified name; * stands for any text."),
        ] = None,
        file: Annotated[
            str | None, Field(description="Part of the file path; * stands for any text.")
        ] = None,
        entrypoint: Annotated[
            str | None,
            Field(
                description="Only symbols an entry point starts in: any, or one of "
                f"{', '.join(ENTRYPOINT_KINDS)}."
            ),
        ] = None,
        route: Annotated[
            str | None,
            Field(description="Part of the entry point's route (GET /users); * for any text."),
        ] = None,
        reaches: Annotated[
            str | None,
            Field(
                description="Only symbols that lead to this one (a qualified name or symbol id), "
                "such as a function or a table."
            ),
        ] = None,
        reached_from: Annotated[
            str | None, Field(description="Only symbols this one leads to.")
        ] = None,
        via: Annotated[
            list[str] | None,
            Field(
                description="The links reaches and reached_from follow, of: "
                f"{', '.join(LINK_KINDS)}. Default: {', '.join(QUERY_VIA)}."
            ),
        ] = None,
        depth: Annotated[
            int, Field(description=f"How many links they follow, 1 to {QUERY_DEPTH_MAX}.")
        ] = QUERY_DEPTH,
        note: Annotated[
            str | None,
            Field(
                description="Only symbols with a team note that is verified or "
                "needs_verification; not_verified: without a verified note; none: without any."
            ),
        ] = None,
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        ref: Annotated[
            str | None, Field(description="Only this indexed branch or tag, or a snapshot of one.")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> GraphMatches:
        """The code symbols that pass every filter given, each with its routes and
        `file:start-end@sha`. For questions over many symbols at once: every route that touches a
        table and has no verified note is entrypoint=http_route, reaches=<table>,
        note=not_verified. The graph holds the links it could resolve, so a missing symbol is
        not proof that there is no link."""
        app = await _open(ctx, workspace, "viewer")
        query = GraphQuery(
            kind=kind,
            name=name,
            file=file,
            entrypoint=entrypoint,
            route=route,
            reaches=reaches,
            reached_from=reached_from,
            via=tuple(via or QUERY_VIA),
            depth=depth,
            note=note,
        )
        notes = notes_of(app)
        try:
            repos = await _repos_at(app, repo, ref)
            return await query_code_graph(app.code_graph, notes, repos, query)
        except EnigramError as e:
            raise _refusal(e) from e

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def compare_refs(
        from_ref: Annotated[
            str, Field(description="The older side: a snapshot, or an indexed branch or tag.")
        ],
        ctx: Context[AppContext],
        to_ref: Annotated[
            str | None,
            Field(description="The newer side (default: the repository as indexed now)."),
        ] = None,
        file: Annotated[
            str | None, Field(description="Only files whose path contains this.")
        ] = None,
        repo: Annotated[
            str | None, Field(description="The repository URL (needed when several).")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> RefDiff:
        """Which functions, classes, tables and routes were added, removed or changed between two
        indexed refs of a repository, such as a release tag and the current code. Each has its
        `file:start-end@sha`; read the code there for what the change is."""
        app = await _open(ctx, workspace, "viewer")
        sides = []
        for ref in (from_ref, to_ref):
            found = await _repos_at(app, repo, ref)
            if len(found) != 1:
                names = ", ".join(f"{r['url']} {r['ref'] or 'default branch'}" for r in found)
                raise _refusal(
                    InvalidArgument(
                        f"{len(found)} indexed repositories match ({names or 'none'})",
                        fix="Pass repo, and to_ref when the repository is indexed at several refs.",
                    )
                )
            sides.append(found[0])
        old, new = sides
        if old["url"] != new["url"]:
            raise _refusal(
                InvalidArgument(
                    f"{from_ref} is of {old['url']}, not of {new['url']}", fix="Pass repo."
                )
            )
        return await compare_indexes(app.code_graph, old, new, file)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def get_annotations(
        symbol: Annotated[
            str,
            Field(description="A qualified name (AuthService.logout) or a symbol id (file#name)."),
        ],
        ctx: Context[AppContext],
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> list[NoteInfo]:
        """The team notes on one code symbol with their trust state: status (verified,
        needs_verification when the code changed since, orphaned, proposed), the conflict flag
        when the note contradicts the code, who verified it and when it expires. Read them
        before relying on or changing the symbol; a note that is not plainly verified is a lead,
        not a fact."""
        app = await _open(ctx, workspace, "viewer")
        notes = notes_of(app)
        out: list[NoteInfo] = []
        resolved = False
        for r in await _repos(app, repo):
            try:
                s = await resolve_symbol(app.code_graph, r["id"], symbol)
            except NotFound:
                continue
            except EnigramError as e:  # ambiguous: the agent must narrow it down
                raise _refusal(e) from e
            resolved = True
            found = await notes.list(target_kind="symbol", repo_id=r["id"], target_ref=s.id)
            out += [_note_info(n, {r["id"]: r["url"]}) for n in found]
        if not resolved:
            raise _refusal(NotFound(f"No symbol {symbol!r} in the indexed repositories"))
        return out

    @mcp.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        )
    )
    async def propose_annotation(
        target: Annotated[
            str,
            Field(
                description="The symbol (qualified name or id), entity name or document name "
                "the note is about."
            ),
        ],
        ctx: Context[AppContext],
        text: Annotated[
            str | None,
            Field(
                description=f"The note, at most {ANNOTATION_MAX_CHARS} characters; defaults to "
                "the text of memory_id."
            ),
        ] = None,
        repo: Annotated[
            str | None,
            Field(description="The repository URL of a symbol target (needed when several)."),
        ] = None,
        ref: Annotated[
            str | None,
            Field(description="The indexed branch or tag of `repo` (needed when several)."),
        ] = None,
        question: Annotated[
            str | None,
            Field(
                description=f"The question this note answers (at most {QUESTION_MAX_CHARS} "
                "characters), kept for the team's regression set."
            ),
        ] = None,
        memory_id: Annotated[
            int | None,
            Field(description="Promote one of your memories (add_memory) into this note."),
        ] = None,
        target_kind: Annotated[
            Literal["symbol", "entity", "document"], Field(description="What `target` names.")
        ] = "symbol",
        scope: Annotated[
            Literal["deps", "body"],
            Field(
                description="deps (default): the note goes stale when the symbol or a callee "
                "changes; body: only the symbol's own body."
            ),
        ] = "deps",
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> Proposed:
        """Propose a team note on a code symbol, an entity or a document: something you
        learned that the code or the documents do not say (behaviour in production, a pitfall,
        a reason). It is stored as `proposed` and is only cited in answers after a human
        verifier approves it; your own key can never approve it. Pass `question` with the
        question it answers, and `memory_id` to promote one of your saved memories."""
        app = await _open(ctx, workspace, "contributor")
        notes = notes_of(app)
        repo_id, url = None, None
        if target_kind == "symbol":
            indexed = await _repos(app, repo)
            repos = [r for r in indexed if ref is None or (r["ref"] or None) == (ref or None)]
            if len(repos) != 1:
                urls = ", ".join(
                    sorted({r["url"] + (f"@{r['ref']}" if r["ref"] else "") for r in indexed})
                )
                raise _refusal(
                    EnigramError(f"pass repo (and ref): one of {urls or 'none indexed'}")
                )
            repo_id, url = repos[0]["id"], repos[0]["url"]
        elif repo is not None or ref is not None:
            raise _refusal(EnigramError("repo and ref are only for symbol targets"))
        key = _api_key(ctx)
        proposal = Proposal(
            target_kind=target_kind,
            target_ref=target,
            text=text,
            repo_id=repo_id,
            question=question,
            memory_id=memory_id,
            scope=scope,
        )
        try:
            note = await propose_note(
                app.cfg,
                app.code_graph,
                notes,
                proposal,
                key or "mcp-anonymous",  # not HTTP's key-less "anonymous": it may verify
                api_key=key,
                memory=app.memory,
            )
        except EnigramError as e:
            raise _refusal(e) from e
        return Proposed(note.id, note.status, note.target_ref, url)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def get_conflicts(
        ctx: Context[AppContext],
        repo: Annotated[
            str | None, Field(description="Only this repository URL (default: all).")
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> Conflicts:
        """Possible contradictions: team notes marked as conflicting with the code, and passages
        of the indexed documents that may contradict the code (excerpt, then the symbols with
        file:start-end@sha and probability). The document matches are found automatically and
        are often wrong: read the cited code before relying on one; only when the code really
        contradicts the document, trust the code and say so. `runs` tells when detection last
        ran per repository; an empty `runs` means it never ran (ask the owner to run
        `enigram conflicts detect`)."""
        app = await _open(ctx, workspace, "viewer")
        repos = await _repos(app, repo)
        view = await conflicts_view(
            app.code_graph, app.notes, app.conflicts, repos, all_notes=repo is None
        )
        urls = {r["id"]: r["url"] for r in repos}
        return Conflicts(
            notes=[_note_info(n, urls) for n in view["notes"]],
            documents=[
                DocConflict(**{**d, "symbols": [ConflictSymbol(**s) for s in d["symbols"]]})
                for d in view["documents"]
            ],
            runs=[
                ConflictRun(
                    r["repo"], r["ref"], r["sha"], r["at"].isoformat(), r["report"]["conflicts"]
                )
                for r in view["runs"]
            ],
        )

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def check_change(
        diff: Annotated[
            str,
            Field(
                description="A unified diff against the indexed commit, as `git diff` prints it, "
                "with paths relative to the repository root."
            ),
        ],
        ctx: Context[AppContext],
        repo: Annotated[
            str | None,
            Field(description="The repository URL the diff is for (needed when several)."),
        ] = None,
        ref: Annotated[
            str | None,
            Field(description="The indexed branch or tag of `repo` (needed when several)."),
        ] = None,
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> ChangeCheck:
        """Check a code change against the team's verified notes before you commit it:
        `violations` are notes the changed code contradicts (with the probability and why) or
        whose symbol the change removes; `uncertain` got no clear verdict, so read them yourself.
        Fix the change or tell the user about every violation. `skipped` lists the parts of the
        diff that were not checked (no indexed symbol there, or the lines differ from the indexed
        commit), so an empty result is only a pass for the symbols in `symbols`. Notes on
        callers of a changed symbol are not checked. `pii` lists the touched SQL columns whose
        names mark them as personal data (email, password, ...): mention them to the user.
        `table_users` lists, for each SQL table the diff touches (a migration), the code whose
        SQL reads or writes it: check those still match the new schema."""
        app = await _open(ctx, workspace, "viewer")
        notes = notes_of(app)
        indexed = await _repos(app, repo)
        repos = [r for r in indexed if ref is None or (r["ref"] or None) == (ref or None)]
        if len(repos) != 1:
            urls = ", ".join(
                sorted({r["url"] + (f"@{r['ref']}" if r["ref"] else "") for r in indexed})
            )
            raise _refusal(EnigramError(f"pass repo (and ref): one of {urls or 'none indexed'}"))
        if app.decider is None:
            off = "check_change needs the decision layer (see DECISION_PROVIDER)"
            raise _refusal(NotConfigured(off))
        key = _api_key(ctx)
        cap = None
        if app.store:  # over HTTP: the daily and per-key caps, as for a query
            try:
                cap = await query_allowance(app.store, app.cfg, key)
            except BudgetExceeded as e:
                raise _refusal(e, "429: ") from e
        with metered(cap, "this check") as meter:
            try:
                return await check_diff(app.decider, app.code_graph, notes, repos[0]["id"], diff)
            except EnigramError as e:
                raise _refusal(e, "429: " if isinstance(e, BudgetExceeded) else "") from e
            finally:
                if app.store and meter.total:
                    await app.store.add_tokens("query", key, meter.total)

    async def _terms(app: AppContext) -> TermRepository:
        if app.terms is not None:
            return app.terms
        if app.store is None:
            raise _refusal(NotConfigured("The glossary needs Postgres"))
        return await (app.deps or deps).new_terms(app.store)

    async def _term_info(app: AppContext, term: Term) -> TermInfo:
        urls = {}
        if app.code_graph is not None and any(link.repo_id for link in term.links):
            urls = {r["id"]: r["url"] for r in await app.code_graph.list_repos()}
        links = [
            TermLinkInfo(link.kind, link.ref, urls.get(link.repo_id), link.method)
            for link in term.links
        ]
        return TermInfo(term.name, term.description, list(term.synonyms), term.status, links)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def search_terms(
        query: Annotated[
            str, Field(description="A business word or part of one; '' lists the glossary.")
        ],
        ctx: Context[AppContext],
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> list[TermInfo]:
        """The team's glossary: business terms whose name, a synonym or the description
        contains `query`, verified first, with the code symbols and documents they live in. Use
        it when a question's words do not appear in the code (\"custom properties\" may be
        `saveEventData`). A `proposed` term is an unchecked draft: a lead, not a fact."""
        app = await _open(ctx, workspace, "viewer")
        found = await (await _terms(app)).list(q=query.strip(), limit=20)
        return [await _term_info(app, t) for t in found]

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def get_term(
        name: Annotated[str, Field(description="The term's name, any case.")],
        ctx: Context[AppContext],
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> TermInfo:
        """One glossary term by name: its meaning, synonyms, status and links. A `proposed`
        term is an unchecked draft; a rejected one is not served."""
        app = await _open(ctx, workspace, "viewer")
        term = await (await _terms(app)).find_name(name.strip())
        if term is None or term.status == "rejected":
            missing = f"No term {name!r}; search_terms finds them by part of a word"
            raise _refusal(NotFound(missing))
        return await _term_info(app, term)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def check_readiness(
        ctx: Context[AppContext],
        workspace: Annotated[
            str | None,
            Field(description="The workspace (see list_workspaces); default: the connection's."),
        ] = None,
    ) -> Readiness:
        """Whether this workspace can answer yet, without calling a model: the indexed
        repositories (commit, flow summaries, code embeddings, whether the remote is ahead), the
        documents by status and whether the decision layer is on. `blockers` mean every answer
        will be empty: tell the user instead of concluding that the code or documents lack
        something. `warnings` mean some answers may be weaker or missing."""
        app = await _open(ctx, workspace, "viewer")
        repos = await app.code_graph.list_repos() if app.code_graph else None
        state = app.index_state or await (app.deps or deps).new_index_state(app.store)
        docs = await documents_overview(state, app.store)
        result = readiness(repos, docs, decision_layer=app.decider is not None)
        return Readiness(**{**result, "repos": [RepoReadiness(**r) for r in result["repos"]]})

    return mcp
