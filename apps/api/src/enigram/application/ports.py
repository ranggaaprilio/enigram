"""Ports: what enigram needs from the outside world, independent of the library behind it."""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from enigram.domain.annotation import ACTIVE_STATUSES

if TYPE_CHECKING:
    import networkx as nx

    from enigram.domain.access import Identity, Principal
    from enigram.domain.annotation import Annotation, AnnotationEvent, SymbolReview
    from enigram.domain.answer import QueryResult
    from enigram.domain.audit import AuditEvent
    from enigram.domain.chat import ChatMessage, ChatSession, CustomAgent
    from enigram.domain.chunk import Chunk, ParsedBook
    from enigram.domain.code import (
        CodeEdge,
        CodeEntrypoint,
        CodeFile,
        CodeSymbol,
        FlowSummary,
        SqlUse,
    )
    from enigram.domain.decision import Decisions, Question
    from enigram.domain.job import Job
    from enigram.domain.memory import Memory, MemorySearch
    from enigram.domain.term import Term


@dataclass(frozen=True)
class DeleteOutcome:
    status: str  # "success", "not_found", or a failure status
    message: str


class KnowledgeEngine(Protocol):
    """The graph + vector index: documents in, answers and graph edits out."""

    async def insert(self, texts: list[str], ids: list[str], citations: list[str]) -> None: ...

    async def doc_statuses(self, ids: list[str]) -> list[dict[str, Any] | None]:
        """One status per id ({"status": "processed" | "failed" | ..., "chunks_count": n}),
        None where the id is not stored."""
        ...

    async def document_ids(self, book: str) -> list[str]:
        """Stored document ids of one book (`<book>-cNNNNN`)."""
        ...

    async def delete_doc(self, doc_id: str) -> DeleteOutcome: ...

    async def query(self, question: str, mode: str, instructions: str) -> "QueryResult": ...

    async def retrieve(self, question: str, mode: str = ...) -> "QueryResult":
        """What query would read (sources, chunks, entities, relations), with no answer."""
        ...

    async def chunk_similarity(self, text: str, limit: int) -> list[tuple[str, float]]:
        """(chunk id, cosine similarity) of the document chunks nearest to `text`, best first."""
        ...

    async def clear_query_cache(self) -> int:
        """Delete the cached answers only; returns how many were dropped."""
        ...

    async def get_entity(self, name: str) -> dict[str, Any] | None: ...

    async def get_relation(self, source: str, target: str) -> dict[str, Any] | None: ...

    async def edit_entity(self, name: str, fields: dict[str, Any]) -> dict[str, Any]:
        """Update fields; never renames the entity."""
        ...

    async def edit_relation(
        self, source: str, target: str, fields: dict[str, Any]
    ) -> dict[str, Any]: ...

    async def merge_entities(
        self, sources: list[str], target: str, description: str | None
    ) -> dict[str, Any]: ...

    async def delete_entity(self, name: str) -> DeleteOutcome: ...

    async def delete_relation(self, source: str, target: str) -> DeleteOutcome: ...


class JobRepository(Protocol):
    """The job queue shared by the API and the index worker, plus the query log."""

    async def close(self) -> None: ...

    async def enqueue(self, kind: str, payload: dict[str, Any]) -> "Job": ...

    async def claim(self) -> "Job | None":
        """The oldest queued job that need not wait (retry_later), now running and with one more
        attempt; two claimers never get the same job."""
        ...

    async def finish(
        self,
        job_id: int,
        status: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        fix: str | None = None,
    ) -> None: ...

    async def retry_later(
        self, job_id: int, delay_secs: int, error: str, result: dict[str, Any] | None = None
    ) -> None:
        """Queued again, not to be claimed before `delay_secs` from now."""
        ...

    async def set_progress(self, job_id: int, progress: dict[str, Any]) -> None:
        """A running job's current stage, read by the Pipeline page."""
        ...

    async def requeue_running(self) -> int:
        """Jobs a stopped worker left running, queued again; failed when that was their last
        attempt. The number queued. Only safe while holding worker_lock."""
        ...

    async def get_job(self, job_id: int) -> "Job | None": ...

    async def active_jobs(self) -> "list[Job]": ...

    def worker_lock(self) -> AbstractAsyncContextManager[None]:
        """One worker for every workspace."""
        ...

    async def claim_any(self) -> "Job | None":
        """The oldest queued job of any registered workspace, now running."""
        ...

    async def requeue_running_any(self) -> int:
        """Running jobs of every registered workspace back to queued; only under worker_lock."""
        ...

    def for_workspace(self, workspace: str) -> "JobRepository":
        """The same connections scoped to another workspace; close() only the store
        open_store returned."""
        ...

    async def add_workspace(self, name: str) -> dict[str, Any] | None:
        """Registers a workspace; None when it already exists."""
        ...

    async def list_workspaces(self) -> list[dict[str, Any]]:
        """Every registered workspace ({name, created_at}), by name."""
        ...

    async def log_query(
        self,
        source: str,
        question: str,
        mode: str,
        result: "QueryResult | None" = None,
        error: str | None = None,
        api_key: str | None = None,
    ) -> int: ...

    async def get_query(self, query_id: int) -> dict[str, Any] | None: ...

    async def answer_sources(self, query_ids: list[int]) -> dict[int, dict[str, Any]]:
        """What a chat shows of these queries' results, by query id: `sources`, `found` and, in
        `extra`, `origins` and `verification`. Queries without a result are left out."""
        ...

    async def list_queries(
        self, limit: int = 50, api_key: str | None = None
    ) -> list[dict[str, Any]]:
        """Newest first, without results; `api_key`: only what that principal asked."""
        ...

    async def search_graph(
        self,
        phrase: str = "",
        limit: int = 50,
        offset: int = 0,
        entity_type: str | None = None,
    ) -> dict[str, list[dict[str, Any]]]: ...

    async def graph_types(self) -> list[dict[str, Any]]: ...

    async def entity_relations(self, name: str, limit: int = 100) -> list[dict[str, Any]]: ...

    async def add_tokens(self, source: str, api_key: str | None, tokens: int) -> None:
        """Tokens one job or query spent today (UTC), for the daily budget."""
        ...

    async def tokens_today(self, api_key: str | None = None) -> int:
        """Tokens spent today (UTC) in the workspace, or by one API key name."""
        ...


class MemoryRepository(Protocol):
    """Short agent notes, scoped to one API key name."""

    async def add(self, text: str, api_key: str | None) -> tuple[int, datetime]: ...

    async def restore(self, items: list[tuple[str, str | None, datetime]]) -> None:
        """Memories from an export: (text, key name, created at). All are embedded before the
        first is stored, so a failing embedding service leaves nothing behind."""
        ...

    async def search(
        self, query: str, api_key: str | None, limit: int = 5, *, every_key: bool = False
    ) -> "MemorySearch":
        """Nearest in meaning to `query`: this key's memories, or with `every_key` every key's
        in the workspace (a maintainer on the Memory page)."""
        ...

    async def get(self, memory_id: int, api_key: str | None) -> "Memory | None":
        """One memory of this key (score 0); None when missing or another key's."""
        ...

    async def list(
        self, api_key: str | None, *, every_key: bool = False, q: str = "", limit: int = 50
    ) -> list["Memory"]:
        """Newest first, with their key and model: this key's, or with `every_key` every key's;
        `q` keeps those whose text contains it (any case)."""
        ...

    async def find(self, memory_id: int) -> "Memory | None":
        """One memory of any key in the workspace; the caller checks who may see it."""
        ...

    async def delete(self, memory_id: int) -> bool:
        """False when there was none. Notes made from it keep their memory_id."""
        ...


class ChatRepository(Protocol):
    """Chat sessions and their messages (plan item 8), scoped to one workspace. Who may read or
    change a session is decided by application/chat.py, not here."""

    async def ensure_schema(self) -> None: ...

    async def create_session(self, owner: str | None, title: str, agent: str) -> "ChatSession": ...

    async def sessions(self, owner: str | None, *, limit: int = 100) -> list["ChatSession"]:
        """Newest activity first: the owner's sessions and the ones others shared."""
        ...

    async def session(self, session_id: int) -> "ChatSession | None": ...

    async def update_session(
        self,
        session_id: int,
        *,
        title: str | None = None,
        shared: bool | None = None,
        agent: str | None = None,
        summary: str | None = None,
        summary_upto: int | None = None,
    ) -> "ChatSession | None":
        """Sets what is not None; a summary only with a summary_upto above the stored one."""
        ...

    async def delete_session(self, session_id: int) -> bool:
        """False when there was none; its messages go with it."""
        ...

    async def add_message(
        self,
        session_id: int,
        role: str,
        text: str,
        *,
        agent: str | None = None,
        query_id: int | None = None,
        tokens: int = 0,
        error: str | None = None,
    ) -> "ChatMessage":
        """Also moves the session's updated_at."""
        ...

    async def messages(self, session_id: int) -> list["ChatMessage"]:
        """Oldest first."""
        ...

    async def set_feedback(self, query_id: int, by: str | None, value: str, comment: str) -> None:
        """One person's verdict on an answer ("up" or "down"), replacing their earlier one."""
        ...

    async def clear_feedback(self, query_id: int, by: str | None) -> None: ...

    async def feedback(self, query_ids: list[int], by: str | None) -> dict[int, dict[str, str]]:
        """This person's own `value` and `comment`, by query id."""
        ...

    async def custom_agents(self) -> list["CustomAgent"]:
        """The workspace's custom agents (C4), by name."""
        ...

    async def add_custom_agent(self, fields: dict[str, Any], by: str | None) -> "CustomAgent":
        """EnigramError when one has that name already."""
        ...

    async def update_custom_agent(self, name: str, fields: dict[str, Any]) -> "CustomAgent | None":
        """Changes the given fields (not the name); None when there is none."""
        ...

    async def delete_custom_agent(self, name: str, fallback: str) -> bool:
        """False when there was none. The sessions it answered for move to `fallback`."""
        ...


class AnnotationRepository(Protocol):
    """Human notes on symbols, entities and documents, scoped to one workspace."""

    async def ensure_schema(self) -> None: ...

    async def create(self, fields: dict[str, Any], actor: str) -> "Annotation":
        """Insert and log a `created` event; `fields` are the Annotation fields minus id and
        timestamps."""
        ...

    async def get(self, annotation_id: int) -> "Annotation | None": ...

    async def for_symbols(
        self, repo_id: int, symbol_ids: list[str]
    ) -> dict[str, list["Annotation"]]:
        """Notes in CITED_STATUSES keyed by symbol id."""
        ...

    async def count_by_symbol(
        self, repo_id: int, statuses: tuple[str, ...] = ACTIVE_STATUSES
    ) -> dict[str, int]:
        """Symbol id -> number of its notes in `statuses` (every status but rejected), for one
        repository; symbols without such notes are absent."""
        ...

    async def search_text(
        self,
        question: str,
        kinds: tuple[str, ...],
        limit: int = 5,
        note_types: tuple[str, ...] | None = None,
    ) -> list["Annotation"]:
        """Notes of these target kinds whose target name appears in the question or whose text
        shares stemmed words with it, best first, ACTIVE_STATUSES only; `note_types` (None: all)
        keeps only those NOTE_TYPES."""
        ...

    async def update(
        self, annotation_id: int, changes: dict[str, Any], actor: str, action: str
    ) -> "Annotation":
        """Apply `changes`, set updated_at, log one event with the old and new values of the
        changed keys; a key that is no annotation field (the decider's `p`) goes into the
        event's `new` only."""
        ...

    async def events(self, annotation_id: int) -> list["AnnotationEvent"]: ...

    async def delete(self, annotation_id: int) -> bool:
        """Remove the note and its events for good; False when there is no such note."""
        ...

    async def expire(self, now: datetime, actor: str) -> list["Annotation"]:
        """Verified notes past verify_by -> needs_verification (reason verify_by), one event
        each."""
        ...

    async def orphan_repo(self, repo_id: int, actor: str) -> int:
        """Every non-rejected symbol note of the repo -> orphaned (reason orphan); the count."""
        ...

    async def version(self, repo_ids: list[int]) -> str:
        """`"<count>:<max updated_at>"` over the repos' symbol notes: the agent cache key."""
        ...

    async def list(
        self,
        *,
        status: str | None = None,
        target_kind: str | None = None,
        repo_id: int | None = None,
        target_ref: str | None = None,
        via: str | None = None,
        conflict: bool | None = None,
        memory_id: int | None = None,
        limit: int = 200,
    ) -> list["Annotation"]:
        """Newest first; `rejected` only when asked for by status."""
        ...

    async def events_since(
        self,
        since: datetime,
        actions: tuple[str, ...],
        limit: int = 200,
        *,
        repo_ids: "list[int] | None" = None,  # quoted: `list` is a method here
    ) -> "list[tuple[AnnotationEvent, Annotation]]":
        """Events of these actions after `since`, oldest first, each with its note as it is
        now. With `repo_ids`, symbol notes only of those repositories (other notes always)."""
        ...

    async def set_review(self, review: "SymbolReview") -> "SymbolReview":
        """Insert or replace the marker of (repo_id, symbol_id); the store sets `at`."""
        ...

    async def delete_review(self, repo_id: int, symbol_id: str) -> bool:
        """True when a marker was removed."""
        ...

    async def reviews(self, repo_id: int) -> dict[str, "SymbolReview"]:
        """Symbol id -> its marker, for one repository."""
        ...


class DocumentParser(Protocol):
    """Turns one PDF or Markdown file into cited chunks; may hold models between documents."""

    def parse(self, path: Path, sha256: str, pages: tuple[int, int] | None = None) -> "ParsedBook":
        """`sha256` is the file's content hash (also the parse cache key); `pages` only applies
        to PDFs."""
        ...

    def close(self) -> None:
        """Release models before the long LLM phase."""
        ...


class IndexState(Protocol):
    """One workspace's manifest (which documents are indexed, and the settings the index was
    built with) and each document's parsed chunks, in Postgres (plans/stateless.md, S1 and S3).
    Where it lives, for messages: Config.manifest_location."""

    async def load_manifest(self) -> dict[str, Any]:
        """{"books": {book: entry}, <index settings>}; {"books": {}} when nothing is indexed."""
        ...

    async def save_manifest(self, manifest: dict[str, Any]) -> None:
        """Replaces the whole manifest: a book missing from `manifest["books"]` is removed."""
        ...

    async def read_chunks(self, book: str) -> list["Chunk"]:
        """In document order; [] when the book has none."""
        ...

    async def write_chunks(self, book: str, chunks: list["Chunk"]) -> None:
        """Replaces the book's chunks."""
        ...

    async def delete_chunks(self, book: str) -> None: ...


class BlobStore(Protocol):
    """One workspace's source files (uploads and Markdown synced from repositories), by file
    name, in the S3-compatible bucket BLOB_URL names (plans/stateless.md, S2 and S7). The worker
    copies a file to local disk before parsing it."""

    async def names(self) -> list[str]:
        """Every stored file name, sorted."""
        ...

    async def put(self, name: str, src: Path) -> None:
        """Stores a copy of `src` as `name`, replacing what was there."""
        ...

    async def get_to(self, name: str, dest: Path) -> None:
        """Writes `name` to `dest`; raises NotFound when it is not stored."""
        ...

    async def delete(self, name: str) -> None:
        """Nothing happens when it is not stored."""
        ...


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text from the model; may be invalid, validate before use


@dataclass(frozen=True)
class ChatReply:
    text: str
    tool_calls: list[ToolCall]
    finish_reason: str  # "stop" | "length" | "tool_calls" | ...
    tokens_in: int
    tokens_out: int
    secs: float


class ChatModel(Protocol):
    """A chat model: one prompt in, the reply out (reasoning blocks removed)."""

    async def complete(
        self, prompt: str, *, temperature: float | None = None, json_mode: bool = False
    ) -> str: ...

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> ChatReply:
        """One chat-completions call with token usage; `tools` in the OpenAI function format."""
        ...


class AnswerScorer(Protocol):
    """Reference-based answer metrics (faithfulness, relevancy, correctness)."""

    async def score(
        self, question: str, answer: str, contexts: list[str], reference: str
    ) -> tuple[dict[str, float | None], dict[str, str]]:
        """Scores per metric (None when it failed) and the reason per failure."""
        ...


class DecisionProvider(Protocol):
    """Calibrated small decisions (noul, choice, score) over one state; the questions are data
    (application/decisions.yaml)."""

    @property
    def name(self) -> str:
        """ "jev" | "llm_judge"."""
        ...

    async def decide(self, state: Any, questions: dict[str, "Question"]) -> "Decisions":
        """Every question answered over the same state, with the provider, model, input tokens
        and seconds of the call."""
        ...

    async def explain(self, prompt: str) -> str:
        """Free text for a person (why a decision came out as it did), from the judge model;
        EnigramError when this provider cannot write it."""
        ...


class CodeEmbedder(Protocol):
    """Embeddings for code text (flow summaries, symbols) and code questions."""

    @property
    def model(self) -> str: ...

    @property
    def dim(self) -> int: ...

    async def embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        """One vector per text; input_type "document" (index) or "query" (search)."""
        ...

    @property
    def rerank_model(self) -> str:
        """The reranker search_code uses (CODE_RERANK_MODEL); "" = none."""
        ...

    async def rerank(self, query: str, documents: list[str]) -> list[int]:
        """Indices of `documents`, most relevant first; EnigramError when the call fails."""
        ...


@dataclass(frozen=True)
class ParsedGraph:
    symbols: list["CodeSymbol"]
    edges: list["CodeEdge"]
    entrypoints: list["CodeEntrypoint"]
    report: dict[str, Any]
    sql: list["SqlUse"] = field(default_factory=list)  # SQL strings in the code (sql.jsonl)


class CodeParser(Protocol):
    def parse(self, root: Path) -> ParsedGraph:
        """Static analysis of a checked-out repository; never runs the repository's code."""
        ...


class CodeGraphRepository(Protocol):
    """The code graph of indexed repositories, scoped to one workspace."""

    async def ensure_schema(self) -> None: ...

    async def replace_repo(
        self,
        url: str,
        ref: str | None,
        commit_sha: str,
        files: list["CodeFile"],
        graph: ParsedGraph,
        *,
        snapshot: bool = False,
    ) -> int:
        """The repo id. One transaction: the old files, symbols, edges and entry points of
        (url, ref) are gone; summaries stay (build_summaries prunes them). `snapshot` counts
        only when (url, ref) is new."""
        ...

    async def stored_graph(self, repo_id: int) -> ParsedGraph:
        """Everything replace_repo stored but the report (empty here), read at one moment."""
        ...

    async def set_report(self, repo_id: int, report: dict[str, Any]) -> None: ...

    async def get_repo(
        self, url: str, ref: str | None, *, snapshots: bool = False
    ) -> dict[str, Any] | None:
        """{"id", "url", "ref", "snapshot", "indexed_sha", "indexed_at", "report"}, None if not
        indexed, or a snapshot (application/snapshots.py) without `snapshots`."""
        ...

    async def list_repos(self, *, snapshots: bool = False) -> list[dict[str, Any]]:
        """The repositories that answers, notes and re-indexing use; with `snapshots`, also the
        snapshots of older refs."""
        ...

    async def entrypoints(self, repo_id: int) -> list[tuple["CodeEntrypoint", "CodeSymbol"]]: ...

    async def symbols_by_id(self, repo_id: int, ids: list[str]) -> dict[str, "CodeSymbol"]: ...

    async def symbols_in_repo(self, repo_id: int) -> list["CodeSymbol"]: ...

    async def find_symbols(self, repo_id: int, names: list[str]) -> list["CodeSymbol"]:
        """Exact qualified_name matches, or qualified names ending in ".<name>"."""
        ...

    async def callees(
        self, repo_id: int, symbol_id: str
    ) -> list[tuple["CodeEdge", "CodeSymbol | None"]]:
        """calls and calls_external edges out of a symbol (None for external); a call to an
        interface or abstract member is followed by one IMPLEMENTATION_CALL edge per
        implementation."""
        ...

    async def callers(self, repo_id: int, symbol_id: str) -> list["CodeSymbol"]:
        """The repository symbols with a `calls` edge to this one, once each, by file and line.
        For an implementation member, a call to the interface or abstract member it implements
        counts too (the inverse of the IMPLEMENTATION_CALL edges of `callees`)."""
        ...

    async def edges_from(
        self, repo_id: int, symbol_id: str, kinds: tuple[str, ...]
    ) -> list[tuple["CodeEdge", "CodeSymbol | None"]]:
        """Edges of the given kinds out of a symbol, with the target symbol when resolved."""
        ...

    async def edges_to(
        self, repo_id: int, dst: str, kinds: tuple[str, ...]
    ) -> list[tuple["CodeEdge", "CodeSymbol | None"]]:
        """Edges of the given kinds into `dst` (a symbol id or an unresolved name), with the
        source symbol, by source file and line."""
        ...

    async def neighbours(
        self, repo_id: int, symbol_ids: list[str], kinds: tuple[str, ...], *, into: bool
    ) -> set[str]:
        """The symbols one edge of these kinds away: those with an edge into one of
        `symbol_ids` when `into`, else those its edges lead to. `calls` goes through interfaces
        as in `callers` and `callees`."""
        ...

    async def query_symbols(
        self,
        repo_id: int,
        *,
        kind: str | None = None,
        name: str | None = None,
        file: str | None = None,
        entrypoint: str | None = None,
        route: str | None = None,
        among: set[str] | None = None,
        without: set[str] | None = None,
        limit: int,
    ) -> tuple[list[tuple["CodeSymbol", list[str]]], int]:
        """The symbols passing every filter given, each with the routes it serves, by file and
        line, and how many there are without `limit`. `name`, `file` and `route` match a part,
        case-insensitive, `*` standing for any text; `entrypoint` is one of ENTRYPOINT_KINDS or
        "any"; `among` and `without` are symbol ids."""
        ...

    async def search(
        self, repo_id: int, query: str, limit: int = 10, *, bodies: bool = False
    ) -> list[tuple[str, float]]:
        """(symbol id, rank) by full-text search over summaries and by qualified name; with
        `bodies` (the agent) also over symbol bodies, weighted lower. The frozen `code` system
        searches without bodies, as in Phase 1."""
        ...

    async def save_summaries(
        self, repo_id: int, commit_sha: str, summaries: list["FlowSummary"], model: str
    ) -> None: ...

    async def summaries(self, repo_id: int, symbol_ids: list[str]) -> dict[str, "FlowSummary"]:
        """Keyed by f"{symbol_id}:{kind}"."""
        ...

    async def delete_summaries_except(self, repo_id: int, keep: list[tuple[str, str]]) -> int:
        """Delete every summary whose (symbol_id, kind) is not in `keep`; returns how many."""
        ...

    async def embedding_hashes(self, repo_id: int, model: str) -> dict[tuple[str, str], str]:
        """(symbol_id, source) -> text_hash of the code_embeddings rows of that model."""
        ...

    async def save_embeddings(
        self, repo_id: int, model: str, rows: list[tuple[str, str, str, list[float]]]
    ) -> None:
        """Upsert (symbol_id, source, text_hash, vector) rows."""
        ...

    async def delete_embeddings_except(
        self, repo_id: int, keep: list[tuple[str, str]], model: str
    ) -> int:
        """Delete rows of other models and rows whose (symbol_id, source) is not in `keep`;
        returns how many."""
        ...

    async def search_vectors(
        self, repo_id: int, vector: list[float], model: str, limit: int
    ) -> list[tuple[str, float]]:
        """(symbol id, best cosine similarity over its rows), best first."""
        ...

    async def routes(
        self, repo_id: int, verb_path: str
    ) -> list[tuple["CodeEntrypoint", "CodeSymbol"]]:
        """HTTP entry points matching "VERB /path"."""
        ...

    async def get_repo_by_id(self, repo_id: int) -> dict[str, Any] | None: ...

    async def repo_workspace(self, repo_id: int) -> str | None:
        """The workspace of a repository id in any workspace (ids are unique database-wide): the
        webhook's lookup, since a push carries no workspace."""
        ...

    async def webhook_secret(self, repo_id: int) -> str | None: ...

    async def set_webhook_secret(self, repo_id: int, secret: str) -> None: ...

    async def set_remote(self, repo_id: int, sha: str | None, error: str | None) -> None:
        """Record a poll of the remote: the head it saw (None keeps the last one seen, as when
        the check failed) and the error, if any; the check time is now."""
        ...

    async def repo_token(self, url: str) -> str | None:
        """The encrypted access token of a private repository URL (repo_auth), or None. Kept
        by URL, not repo id: a repository has none before its first index."""
        ...

    async def set_repo_token(self, url: str, sealed: str) -> None: ...

    async def delete_repo_token(self, url: str) -> None: ...

    async def private_urls(self) -> set[str]:
        """URLs with an access token, for the `private` flag of GET /repos."""
        ...

    async def delete_repo(self, repo_id: int) -> None:
        """The repo row and, by cascade, its files, symbols, edges, entry points, summaries,
        embeddings and symbol changes."""
        ...

    async def symbol_hashes(self, repo_id: int) -> dict[str, str]:
        """symbol id -> body_hash."""
        ...

    async def files(self, repo_id: int) -> list["CodeFile"]: ...

    async def import_edges(self, repo_id: int) -> list[tuple[str, str]]:
        """(importing file, imported file) for resolved `imports` edges."""
        ...

    async def record_symbol_changes(
        self, repo_id: int, sha: str, changes: list[tuple[str, str | None, str | None]]
    ) -> None:
        """(symbol id, old hash, new hash) rows into code_symbol_changes."""
        ...

    async def symbols_by_hash(self, repo_id: int, body_hashes: list[str]) -> list["CodeSymbol"]: ...

    async def record_index(self, repo_id: int, sha: str) -> None:
        """One row per index of a repository, written after its symbol changes."""
        ...

    async def indexed_at(self, repo_id: int, sha: str) -> datetime | None:
        """When commit `sha` (a prefix) was last indexed for this repository, after its own
        symbol changes; None when it never was."""
        ...

    async def symbol_changes(
        self, repo_id: int, since: datetime | None = None, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """{"symbol_id", "old_hash", "new_hash", "sha", "at"} oldest first, after `since`. Rows
        exist only from the second index of a repository on (the first has nothing to diff)."""
        ...


class TermRepository(Protocol):
    """Glossary terms of one workspace (domain/term.py); a name is unique in it, any case."""

    async def ensure_schema(self) -> None: ...

    async def create(self, fields: dict[str, Any], actor: str) -> "Term":
        """`fields` are the Term fields minus id, author and timestamps; EnigramError when the
        name (any case) is taken."""
        ...

    async def get(self, term_id: int) -> "Term | None": ...

    async def find_name(self, name: str) -> "Term | None":
        """The term with this name, any case and any status (rejected too)."""
        ...

    async def list(
        self, *, status: str | None = None, q: str = "", limit: int = 200
    ) -> list["Term"]:
        """Verified first, then by name; `rejected` only when asked for by status; `q` keeps
        those whose name, a synonym or the description contains it (any case)."""
        ...

    async def update(self, term_id: int, fields: dict[str, Any]) -> "Term":
        """NotFound for an unknown id; EnigramError when a new name is taken."""
        ...

    async def delete(self, term_id: int) -> bool: ...


class ConflictRepository(Protocol):
    """Docs-vs-code detection results (entity <-> symbol links, contradictions, one run per
    repository) and the LightRAG tables they are read from, scoped to one workspace."""

    async def ensure_schema(self) -> None: ...

    async def entities(self, books: list[str]) -> list[dict[str, Any]]:
        """{"name", "type", "description", "chunk_ids"} of the graph entities with a source
        chunk in one of `books` (only those chunk ids); [] before any document was indexed."""
        ...

    async def chunks(self, ids: list[str]) -> dict[str, str]:
        """Chunk id -> text; {} before any document was indexed."""
        ...

    async def replace(
        self,
        repo_id: int,
        sha: str,
        links: list[dict[str, Any]],
        conflicts: list[dict[str, Any]],
        report: dict[str, Any],
    ) -> None:
        """One transaction: the repo's links and conflicts become these; its run row is
        upserted."""
        ...

    async def links(self, repo_id: int) -> list[dict[str, Any]]:
        """{"entity", "symbol_id", "p"}."""
        ...

    async def conflicts(self, repo_ids: list[int]) -> list[dict[str, Any]]:
        """{"repo_id", "entity", "symbol_id", "chunk_ids", "doc_excerpt", "p", "provider"},
        highest p first."""
        ...

    async def runs(self, repo_ids: list[int]) -> list[dict[str, Any]]:
        """{"repo_id", "sha", "at", "report"}."""
        ...


class DashboardStats(Protocol):
    """Read-only totals for the Dashboard (plan item 6), counted in the database from the tables
    other repositories write, for one workspace. `since` is a UTC day, included; days are UTC
    days, as the token budget's."""

    async def tokens_by_source(self, since: date) -> list[dict[str, Any]]:
        """{"day", "source", "tokens"} per day and source ("query", "job:<kind>")."""
        ...

    async def tokens_by_key(self, since: date) -> list[dict[str, Any]]:
        """{"day", "api_key", "tokens"} per day and key name ("" = no key)."""
        ...

    async def questions_by_day(self, since: date) -> list[dict[str, Any]]:
        """{"day", "asked", "unanswered", "errors"}; only days with a question."""
        ...

    async def questions(self, since: date) -> dict[str, Any]:
        """{"asked", "unanswered", "errors", "p50_secs", "p95_secs"}; the latencies are None
        without a timed question."""
        ...

    async def routes(self, since: date) -> list[dict[str, Any]]:
        """{"targets" ("code", "docs", "code+docs"), "method", "count"} of the routed answers."""
        ...

    async def origins(self, since: date) -> dict[str, int]:
        """Answer sentences per origin label (domain.origin.ORIGINS)."""
        ...

    async def weak_answers(self, since: date, limit: int) -> list[dict[str, Any]]:
        """The answers of application/dashboard.weak_answers, newest first: {"id", "source",
        "question", "created_at", "found", "sentences", "unsupported", "partly" (sentences),
        "repos" (names the agent looked in), "target" (the first cited symbol, or None), "down"
        (readers), "comments"}."""
        ...

    async def repo_sizes(self) -> dict[int, dict[str, int]]:
        """Repo id -> {"files", "symbols", "entrypoints"}."""
        ...

    async def index_jobs(self, url: str, ref: str | None, limit: int) -> list[dict[str, Any]]:
        """The repository's index_repo jobs, newest first: {"id", "status", "trigger",
        "created_at", "started_at", "finished_at", "error", "fix", "result"} (result as stored)."""
        ...

    async def entrypoint_reviews(self) -> dict[str, int]:
        """{"entrypoints", "reviewed", "current"}: entry point symbols, those with a "looks
        right" marker, and those whose marker still matches the summary shown now."""
        ...

    async def notes(self) -> list[dict[str, Any]]:
        """{"note_type", "status", "count"}."""
        ...

    async def attention(self, since: datetime) -> dict[str, int]:
        """What waits for a person: notes by inbox reason ("proposed", "needs_verification",
        "orphaned", "note_conflicts"), "doc_conflicts", and the jobs that ended "failed" or
        "budget_exceeded" since `since`."""
        ...


class PrincipalRepository(Protocol):
    """API keys (later users) and their role per workspace; global, not scoped to a workspace."""

    async def ensure_schema(self) -> None: ...

    async def by_key_hash(self, key_hash: str) -> "Principal | None":
        """The principal of a key, unless revoked."""
        ...

    async def by_name(self, name: str) -> "Principal | None": ...

    async def create(
        self,
        name: str,
        kind: str,
        key_hash: str | None,
        default_workspace: str | None,
        *,
        owner: bool = False,
    ) -> "Principal":
        """Raises EnigramError when the name is taken."""
        ...

    async def set_key_hash(self, principal_id: int, key_hash: str) -> None: ...

    async def set_owner(self, principal_id: int, owner: bool) -> None: ...

    async def set_default_workspace(self, principal_id: int, workspace: str) -> None: ...

    async def revoke(self, principal_id: int) -> None:
        """The key stops working; the row, its name and its memberships stay for the record."""
        ...

    async def roles(self, principal_id: int) -> dict[str, str]:
        """Workspace -> role."""
        ...

    async def set_role(self, workspace: str, principal_id: int, role: str) -> None: ...

    async def remove_member(self, workspace: str, principal_id: int) -> bool: ...

    async def list(self) -> list[tuple["Principal", bool, dict[str, str]]]:
        """Every principal with whether it is revoked and its roles, by name."""
        ...

    async def is_revoked(self, principal_id: int) -> bool: ...

    async def set_display_name(self, principal_id: int, display_name: str | None) -> None: ...

    # Web sessions of signed-in users (R4); the token itself is never stored, only its hash.
    async def create_session(
        self, principal_id: int, token_hash: str, expires_at: datetime
    ) -> None: ...

    async def by_session(self, token_hash: str) -> "Principal | None":
        """The principal of a session not expired, unless revoked."""
        ...

    async def delete_session(self, token_hash: str) -> None: ...


class AuditLog(Protocol):
    """Who changed members, keys, repositories, sources and the graph; global, append-only."""

    async def ensure_schema(self) -> None: ...

    async def add(
        self, workspace: str | None, actor: str, action: str, target: str, details: dict[str, Any]
    ) -> None:
        """`workspace` None: the change concerns the whole server."""
        ...

    async def list(
        self, workspace: str, *, server: bool = False, before: int | None = None, limit: int = 100
    ) -> list["AuditEvent"]:
        """Newest first; `server` adds the whole server's entries, `before` an id to page from."""
        ...


class IdentityProvider(Protocol):
    """The login provider (OpenID Connect) the web UI's users sign in with."""

    async def authorize_url(self, state: str, nonce: str, verifier: str) -> str:
        """Where to send the browser; `verifier` is the PKCE secret, sent as its S256 hash."""
        ...

    async def identity(self, code: str, verifier: str, nonce: str) -> "Identity":
        """Redeems the callback's code and checks the ID token (signature, issuer, audience,
        expiry, nonce); EnigramError when anything does not hold."""
        ...


@dataclass
class Deps:
    """The driven side, as factories: each use case opens what it needs when it needs it (no
    parser when nothing changed, no index on a fresh deployment). Built by bootstrap.build_deps;
    tests swap single fields."""

    # open_engine(require_index=True): an async context manager yielding a KnowledgeEngine.
    open_engine: Callable[..., AbstractAsyncContextManager[KnowledgeEngine]]
    open_store: Callable[[], Awaitable[JobRepository]]  # the job queue and query log
    # new_memory(store): agent memories, sharing the store's connections (store.close() ends both).
    new_memory: Callable[[JobRepository], Awaitable[MemoryRepository]]
    load_graph: Callable[[], Awaitable["nx.Graph"]]  # the entity graph, for the index report
    new_parser: Callable[[], DocumentParser]
    check_llm: Callable[[], Awaitable[Any]]  # fails fast on a misconfigured LLM endpoint
    generator: Callable[[], ChatModel]  # the answer/summary/agent model (cfg, not cfg.judge)
    code_parser: Callable[[], CodeParser]
    # new_code_graph(store): the code graph, sharing the store's pool like new_memory.
    new_code_graph: Callable[[JobRepository], Awaitable[CodeGraphRepository]]
    # new_annotations(store): human notes, sharing the store's pool like new_memory.
    new_annotations: Callable[[JobRepository], Awaitable[AnnotationRepository]]
    # new_conflicts(store): docs-vs-code results; open it after new_code_graph (FK to code_repos).
    new_conflicts: Callable[[JobRepository], Awaitable[ConflictRepository]]
    # new_terms(store): the glossary (feature 3), sharing the store's pool like new_memory.
    new_terms: Callable[[JobRepository], Awaitable[TermRepository]]
    # new_principals(store): API keys and roles (RBAC), sharing the store's pool like new_memory.
    new_principals: Callable[[JobRepository], Awaitable[PrincipalRepository]]
    # new_audit(store): the audit log, sharing the store's pool like new_memory.
    new_audit: Callable[[JobRepository], Awaitable[AuditLog]]
    # new_stats(store): the Dashboard's totals, read-only over the store's pool.
    new_stats: Callable[[JobRepository], Awaitable[DashboardStats]]
    # new_chat(store): chat sessions and messages, sharing the store's pool like new_memory.
    new_chat: Callable[[JobRepository], Awaitable[ChatRepository]]
    # new_index_state(store): the manifest and chunks, over the store's pool.
    new_index_state: Callable[[JobRepository], Awaitable[IndexState]]
    new_blob_store: Callable[[], BlobStore]  # the source files (BLOB_URL's bucket)
    judge: Callable[[], ChatModel]  # the evaluation judge model
    answer_scorer: Callable[[], AnswerScorer]
    decider: Callable[[], DecisionProvider]  # the decision layer (Jev, or the DeepSeek judge)
    # the code embedder (CODE_EMBED_MODEL): index-time vectors and search_code queries
    code_embedder: Callable[[], CodeEmbedder]
    query_budget: dict[str, int]  # the engine's retrieval token caps, recorded in eval reports
    # The OIDC login provider (R4); None without OIDC_ISSUER.
    identity_provider: Callable[[], "IdentityProvider | None"] = lambda: None
