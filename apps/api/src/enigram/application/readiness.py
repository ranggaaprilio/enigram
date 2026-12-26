"""Whether a workspace can answer yet, for agents (check_readiness over MCP) and for the web
UI's first steps (GET /readiness): an empty answer is more often a workspace that is not set up
than a question with no answer. Reads only what is stored: no model call and no configuration
values, so any member may see it."""

from typing import TYPE_CHECKING, Any

from enigram.application.dashboard import remote_status
from enigram.application.documents import documents_overview

if TYPE_CHECKING:
    from enigram.application.ports import CodeGraphRepository, IndexState, JobRepository
    from enigram.domain.code import CodeEntrypoint, CodeSymbol

EXAMPLE_REPOS = 3  # repositories the example questions come from, the last indexed first
EXAMPLES = 4
WRITES = ("POST ", "PUT ", "PATCH ", "DELETE ")


def _name(repo: dict[str, Any]) -> str:
    return repo["url"] + (f"@{repo['ref']}" if repo["ref"] else "")


def readiness(
    repos: list[dict[str, Any]] | None,
    documents: list[dict[str, Any]],
    decision_layer: bool,
) -> dict[str, Any]:
    """`repos` as list_repos returns them, None without a code graph; `documents` as
    documents_overview returns them. `blockers` make every answer empty; `warnings` make some
    answers weaker or missing. Ready means no blockers."""
    blockers: list[str] = []
    warnings: list[str] = []
    rows = []
    usable = 0
    for repo in repos or []:
        report = repo["report"] or {}
        issues = []
        # index_code stores a warning only when the code graph got no symbols.
        if report.get("warning"):
            issues.append("no symbols in the code graph, so questions about it find nothing")
        else:
            usable += 1
        flows = (report.get("summaries") or {}).get("flows")
        embedded = (report.get("embeddings") or {}).get("texts")
        if not flows:
            issues.append("no flow summaries, so questions about what a flow does are weaker")
        if not embedded:
            issues.append("no code embeddings, so code search matches names and words only")
        remote = remote_status(repo)
        if remote == "behind":
            issues.append("the remote has commits newer than the indexed one")
        elif remote == "unreachable":
            issues.append("the last check of the remote failed, so it may be out of date")
        warnings += [f"{_name(repo)}: {issue}" for issue in issues]
        at = repo["indexed_at"]
        rows.append(
            {
                "repo": repo["url"],
                "ref": repo["ref"],
                "indexed_sha": repo["indexed_sha"],
                "indexed_at": at.isoformat() if at else None,
                "flows": flows,
                "embeddings": embedded,
                "remote": remote,
            }
        )
    if repos is None:
        warnings.append("Code questions are unavailable: the code graph needs Postgres")
    counts: dict[str, int] = {}
    for doc in documents:
        status = doc["status"] or "unknown"
        counts[status] = counts.get(status, 0) + 1
    if counts.get("failed"):
        warnings.append(f"{counts['failed']} document(s) failed to index (see list_documents)")
    pending = sum(n for s, n in counts.items() if s not in ("indexed", "failed"))
    if pending:
        warnings.append(f"{pending} document(s) are not indexed yet (see list_documents)")
    if not decision_layer:
        warnings.append(
            "The decision layer is off: check_change is unavailable and answers skip the abstain "
            "guard (whether the sources read contain what the question asks)"
        )
    if not usable and not counts.get("indexed"):
        blockers.append(
            "Nothing is indexed: no repository with symbols and no indexed document, so every "
            "answer is empty. Ask a workspace admin to add a repository or upload documents"
        )
    return {
        "ready": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "repos": rows,
        "documents": counts,
        "decision_layer": decision_layer,
    }


def example_questions(
    entries: list[tuple["CodeEntrypoint", "CodeSymbol"]], titles: list[str]
) -> list[str]:
    """Up to EXAMPLES questions this workspace can answer, from fixed templates: about a route
    that writes, one that reads, a page, a background job, and an indexed document. Of each kind
    the entry point with the longest handler, as there is the most to ask about it."""
    longest = sorted(entries, key=lambda e: (e[1].line_start - e[1].line_end, e[0].route))
    writes = [e.route for e, _ in longest if e.kind == "http_route" and e.route.startswith(WRITES)]
    reads = [e.route for e, _ in longest if e.kind == "http_route" and e.route not in writes]
    pages = [e.route for e, _ in longest if e.kind == "page"]
    jobs = [f"{e.kind} {e.route}" for e, _ in longest if e.kind in ("cron", "event", "job")]
    kinds = [
        [f"Walk through {r}: what is checked, and what does it change?" for r in writes],
        [f"What does {r} return, and who may call it?" for r in reads],
        [f"What does the page {r} show, and where does its data come from?" for r in pages],
        [f"What does the {r} do, and what starts it?" for r in jobs],
        [f"What does “{t}” say, in short?" for t in titles],
    ]
    # One of each kind first, then the second of each.
    longest_kind = max(len(k) for k in kinds)
    found = [k[i] for i in range(longest_kind) for k in kinds if i < len(k)]
    return list(dict.fromkeys(found))[:EXAMPLES]


async def first_steps(
    graph: "CodeGraphRepository | None",
    state: "IndexState",
    store: "JobRepository",
    decision_layer: bool,
) -> dict[str, Any]:
    """`readiness`, and what a new workspace's first steps need: `indexing` (index jobs queued or
    running), `asked` (a question was asked before) and `examples` (example_questions)."""
    repos = await graph.list_repos() if graph else None
    documents = await documents_overview(state, store)
    last = sorted(
        (r for r in repos or [] if r["indexed_at"]), key=lambda r: r["indexed_at"], reverse=True
    )
    entries = [
        entry for r in last[:EXAMPLE_REPOS] if graph for entry in await graph.entrypoints(r["id"])
    ]
    titles = [d["title"] or d["book"] for d in documents if d["status"] == "indexed"]
    return {
        **readiness(repos, documents, decision_layer),
        "indexing": sum(
            j.kind in ("index", "index_repo") and not j.payload.get("snapshot")
            for j in await store.active_jobs()
        ),
        "asked": bool(await store.list_queries(1)),
        "examples": example_questions(entries, titles),
    }
