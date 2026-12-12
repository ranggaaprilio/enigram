"""Whether a workspace can answer yet, for agents (check_readiness over MCP): an empty answer is
more often a workspace that is not set up than a question with no answer. Reads only what is
stored: no model call and no configuration values, so any member may see it."""

from typing import Any

from enigram.application.dashboard import remote_status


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
