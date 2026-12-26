"""Export and import of what people and agents wrote in a workspace: notes, glossary terms and
memories (plans/improve-3-agent-surfaces.md, 3.2). The rest is made again from the sources.

A repository is named by its URL and ref, as its id means nothing elsewhere. An import only adds:
what the workspace already has is skipped, so the same file can be imported again, for example
after a missing repository was indexed. No chat model is called; memories are embedded again."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from enigram.application.glossary import clean_term
from enigram.application.ports import (
    AnnotationRepository,
    CodeGraphRepository,
    MemoryRepository,
    TermRepository,
)
from enigram.application.staleness import check_repo
from enigram.domain.annotation import (
    ANNOTATION_MAX_CHARS,
    DEFAULT_NOTE_TYPE,
    NOTE_TYPES,
    SCOPES,
    STATUSES,
    TARGET_KINDS,
    VIAS,
)
from enigram.domain.memory import MEMORY_MAX_CHARS
from enigram.domain.term import (
    GENERATION_STATUSES,
    LINK_KINDS,
    LINK_METHODS,
    MAX_LINKS,
    TERM_STATUSES,
    TermLink,
)

log = logging.getLogger(__name__)
EVERYTHING = 2**31 - 1  # the lists' `limit`


def _one_of(allowed: tuple[str, ...]) -> Callable[[str], str]:
    def check(value: str) -> str:
        if value not in allowed:
            raise ValueError(f"must be one of {allowed}")
        return value

    return check


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelled field is an error, not a loss

    @field_validator("*")
    @classmethod
    def _storable(cls, value: Any) -> Any:
        """Postgres refuses a NUL in a text, which would stop an import halfway."""
        if any(
            isinstance(v, str) and "\0" in v for v in (value if type(value) is list else [value])
        ):
            raise ValueError("must not hold a NUL character")
        return value


class RepoRef(_Item):
    url: str
    ref: str | None = None


class NoteItem(_Item):
    target_kind: Annotated[str, AfterValidator(_one_of(TARGET_KINDS))]
    target_ref: str = Field(min_length=1)
    repo: RepoRef | None = None  # symbol notes; None when it was deleted before the export
    scope: Annotated[str, AfterValidator(_one_of(SCOPES))] = "deps"
    text: str = Field(min_length=1, max_length=ANNOTATION_MAX_CHARS)
    note_type: Annotated[str, AfterValidator(_one_of(NOTE_TYPES))] = DEFAULT_NOTE_TYPE
    author: str = Field(min_length=1)
    by: str = ""
    owner: str
    status: Annotated[str, AfterValidator(_one_of(STATUSES))]
    reason: str | None = None
    conflict: bool = False
    conflict_reason: str | None = None
    target_hash: str | None = None
    deps_hash: str | None = None
    verified_by: str | None = None
    verified_at: AwareDatetime | None = None
    verify_by: AwareDatetime | None = None
    via: Annotated[str, AfterValidator(_one_of(VIAS))] = "api"
    question: str | None = None
    summary_kind: str | None = None
    summary_text: str | None = None
    created_at: AwareDatetime


class LinkItem(_Item):
    kind: Annotated[str, AfterValidator(_one_of(LINK_KINDS))]
    ref: str = Field(min_length=1)
    repo: RepoRef | None = None  # symbol links
    method: Annotated[str, AfterValidator(_one_of(LINK_METHODS))] = "human"


class TermItem(_Item):
    name: str
    description: str = ""
    synonyms: list[str] = []
    links: list[LinkItem] = Field(default=[], max_length=MAX_LINKS)
    status: Annotated[str, AfterValidator(_one_of(TERM_STATUSES))]
    generation_status: Annotated[str, AfterValidator(_one_of(GENERATION_STATUSES))] = "ok"
    author: str = Field(min_length=1)
    verified_by: str | None = None
    verified_at: AwareDatetime | None = None
    created_at: AwareDatetime


class MemoryItem(_Item):
    text: str = Field(min_length=1, max_length=MEMORY_MAX_CHARS)
    api_key: str | None = None  # the name of the key it belongs to
    created_at: AwareDatetime


class KnowledgeFile(_Item):
    format: Literal["enigram-knowledge"] = "enigram-knowledge"
    version: Literal[1]
    workspace: str = ""  # where it came from, for the reader
    exported_at: AwareDatetime | None = None
    notes: list[NoteItem] = []
    terms: list[TermItem] = []
    memories: list[MemoryItem] = []


async def export_knowledge(
    workspace: str,
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    terms: TermRepository,
    memory: MemoryRepository,
) -> KnowledgeFile:
    """Everything, oldest first, rejected ones included. Not in the file: a note's history, and
    which memory it was made from."""
    repos = {r["id"]: RepoRef(url=r["url"], ref=r["ref"]) for r in await graph.list_repos()}
    found_notes = [
        *await notes.list(limit=EVERYTHING),
        *await notes.list(status="rejected", limit=EVERYTHING),
    ]
    found_terms = [
        *await terms.list(limit=EVERYTHING),
        *await terms.list(status="rejected", limit=EVERYTHING),
    ]
    found_memories = await memory.list(None, every_key=True, limit=EVERYTHING)

    def fields(item: type[BaseModel], row: Any, *skip: str) -> dict[str, Any]:
        return {f: getattr(row, f) for f in item.model_fields if f not in skip}

    return KnowledgeFile(
        version=1,
        workspace=workspace,
        exported_at=datetime.now(UTC),
        notes=[
            NoteItem(**fields(NoteItem, n, "repo"), repo=repos.get(n.repo_id or 0))
            for n in sorted(found_notes, key=lambda n: n.id)
        ],
        terms=[
            TermItem(
                **fields(TermItem, t, "links", "synonyms"),
                synonyms=list(t.synonyms),
                links=[
                    LinkItem(
                        kind=k.kind, ref=k.ref, repo=repos.get(k.repo_id or 0), method=k.method
                    )
                    for k in t.links
                ],
            )
            for t in sorted(found_terms, key=lambda t: t.id)
        ],
        memories=[
            MemoryItem(**fields(MemoryItem, m)) for m in sorted(found_memories, key=lambda m: m.id)
        ],
    )


class _Repos:
    """The workspace's repositories by the file's URL and ref, and those it does not have."""

    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows
        self.missing: dict[tuple[str, str | None], int] = {}  # -> notes and links left out

    def find(self, wanted: RepoRef) -> dict[str, Any] | None:
        """The same URL and ref, else the only repository with that URL."""
        same = [r for r in self.rows if r["url"] == wanted.url]
        exact = [r for r in same if r["ref"] == wanted.ref]
        found = exact or same
        if len(found) == 1:
            return found[0]
        key = (wanted.url, wanted.ref)
        self.missing[key] = self.missing.get(key, 0) + 1
        return None


async def import_knowledge(
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    terms: TermRepository,
    memory: MemoryRepository,
    file: KnowledgeFile,
    actor: str,
) -> dict[str, Any]:
    """Adds what the workspace does not have yet, and says what it left out. Notes are then
    compared with the code as after a re-index: changed code flags them, a symbol that is gone
    orphans them."""
    cleaned = [clean_term(t.name, t.description, t.synonyms) for t in file.terms]
    repos = _Repos(await graph.list_repos())
    # First, as the only step that calls a service: when that fails nothing has been added.
    memories = await _memories(memory, file.memories)
    added_terms = await _terms(graph, terms, repos, file.terms, cleaned)
    added_notes = await _notes(graph, notes, repos, file.notes, actor)
    result = {
        "notes": added_notes,
        "terms": added_terms,
        "memories": memories,
        "missing_repos": [
            {"url": url, "ref": ref, "left_out": n} for (url, ref), n in repos.missing.items()
        ],
    }
    log.info("[knowledge] %s imported: %s", actor, result)
    return result


async def _memories(memory: MemoryRepository, items: list[MemoryItem]) -> dict[str, int]:
    have = {(m.api_key, m.text) for m in await memory.list(None, every_key=True, limit=EVERYTHING)}
    new: dict[tuple[str | None, str], MemoryItem] = {}
    for item in items:
        if (item.api_key, item.text) not in have:
            new.setdefault((item.api_key, item.text), item)
    if new:
        await memory.restore([(i.text, i.api_key, i.created_at) for i in new.values()])
    return {"added": len(new), "skipped": len(items) - len(new)}


async def _terms(
    graph: CodeGraphRepository,
    terms: TermRepository,
    repos: _Repos,
    items: list[TermItem],
    cleaned: list[dict[str, Any]],
) -> dict[str, int]:
    added = links_left_out = 0
    for item, content in zip(items, cleaned, strict=True):
        if await terms.find_name(content["name"]) is not None:
            continue
        links = []
        for link in item.links:
            repo_id = None
            if link.kind == "symbol":
                repo = repos.find(link.repo) if link.repo else None
                if repo is None or not await graph.symbols_by_id(repo["id"], [link.ref]):
                    links_left_out += 1
                    continue
                repo_id = repo["id"]
            links.append(TermLink(link.kind, link.ref, repo_id, link.method))
        kept = ("status", "generation_status", "verified_by", "verified_at", "created_at")
        fields = {**content, "links": tuple(links), **{k: getattr(item, k) for k in kept}}
        await terms.create(fields, item.author)
        added += 1
    return {"added": added, "skipped": len(items) - added, "links_left_out": links_left_out}


async def _notes(
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    repos: _Repos,
    items: list[NoteItem],
    actor: str,
) -> dict[str, int]:
    have = [
        *await notes.list(limit=EVERYTHING),
        *await notes.list(status="rejected", limit=EVERYTHING),
    ]
    # Its author and time find a note again that was edited, or followed its symbol to another
    # file, since the last import; its target and text one that was written here separately.
    written = {(n.author, n.created_at) for n in have}
    said = {(n.repo_id, n.target_kind, n.target_ref, n.text) for n in have}
    counts = {"added": 0, "skipped": 0, "left_out": 0}
    touched: dict[int, dict[str, Any]] = {}
    for item in items:
        repo = repos.find(item.repo) if item.target_kind == "symbol" and item.repo else None
        if item.target_kind == "symbol" and item.repo and repo is None:
            counts["left_out"] += 1
            continue
        repo_id = repo["id"] if repo else None
        key = (repo_id, item.target_kind, item.target_ref, item.text)
        if key in said or (item.author, item.created_at) in written:
            counts["skipped"] += 1
            continue
        said.add(key)
        fields = item.model_dump(exclude={"repo"}) | {"repo_id": repo_id}
        if item.target_kind == "symbol" and repo is None and item.status != "rejected":
            fields |= {"status": "orphaned", "reason": "orphan"}
        await notes.create(fields, actor)
        counts["added"] += 1
        if repo:
            touched[repo["id"]] = repo
    checked = [
        await check_repo(graph, notes, repo_id, repo["indexed_sha"])  # no decider: no model
        for repo_id, repo in touched.items()
    ]
    counts["needs_verification"] = sum(
        c["flagged_hash"] + c["flagged_deps"] + c["relinked"] for c in checked
    )
    counts["orphaned"] = sum(c["orphaned"] for c in checked)
    return counts
