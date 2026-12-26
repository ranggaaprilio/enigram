"""Snapshots: the code graph of a repository at an older branch or tag, kept next to the one that
follows the repository. Only the graph is stored: no summaries, embeddings, documents or clone, so
making one costs no tokens. `list_repos` and `get_repo` leave snapshots out unless asked, so
answers, notes, re-indexing and the Dashboard see only the repository itself."""

from collections.abc import Iterable
from typing import Any

from enigram.application.ports import CodeGraphRepository
from enigram.domain.errors import EnigramError, InvalidArgument, RepoNotIndexed

SNAPSHOTS_MAX = 5  # per repository URL (owner decision, 2026-12-26)


async def snapshots_of(graph: CodeGraphRepository, url: str) -> list[dict[str, Any]]:
    rows = await graph.list_repos(snapshots=True)
    return [r for r in rows if r["snapshot"] and r["url"] == url]


async def check_index_target(
    graph: CodeGraphRepository,
    url: str,
    ref: str | None,
    *,
    snapshot: bool,
    queued: Iterable[str] = (),
) -> None:
    """Refuse an index that would turn a snapshot into a repository or the reverse, a snapshot
    of a repository that is not indexed, and one too many (`queued`: refs whose snapshot jobs
    have not run yet)."""
    existing = await graph.get_repo(url, ref, snapshots=True)
    if not snapshot:
        if existing and existing["snapshot"]:
            raise EnigramError(
                f"{ref} of {url} is stored as a snapshot",
                fix="Delete the snapshot first (DELETE /repos/{id}), then index the ref.",
            )
        return
    if not ref:
        raise InvalidArgument("A snapshot needs a branch or tag")
    if existing and not existing["snapshot"]:
        raise EnigramError(f"{ref} of {url} is already indexed as a repository")
    if not any(r["url"] == url for r in await graph.list_repos()):
        raise RepoNotIndexed(f"{url} is not indexed; index it before making a snapshot")
    refs = {r["ref"] for r in await snapshots_of(graph, url)}
    if len(refs | set(queued) | {ref}) > SNAPSHOTS_MAX:
        raise EnigramError(
            f"{url} already has {SNAPSHOTS_MAX} snapshots ({', '.join(sorted(refs))})",
            fix="Delete one you no longer need (DELETE /repos/{id}) and try again.",
        )
