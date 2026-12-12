"""Note proposals from a repository's commit messages (plans/ontology-features.md, feature 5, N3):
the first version of idea 3 (Arkeolog) from `git log` only, no GitHub API.

The commits come from the code agent's store of the repository (repo_store: bare, full history,
no blobs), newest first from the indexed commit. A commit is read when its message has a body
(a subject alone rarely says why) and it is not a dependency bot's. Its paragraphs are the
passages, and the targets are the indexed symbols in the files it touched; application/
note_mining.py does the rest. Each kept statement becomes a `proposed` note via "git" on its
symbol, citing the commit, for a maintainer to approve in the Inbox. A commit already cited by a
note on that symbol (rejected ones included) is not proposed again, so a run can be repeated."""

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any

from enigram.application import repo_store
from enigram.application.annotations import Proposal, propose_annotation
from enigram.application.note_mining import Mined, Passage, Target, mine_notes
from enigram.application.ports import AnnotationRepository, ChatModel, CodeGraphRepository
from enigram.application.repo_auth import token_for
from enigram.config import Config
from enigram.domain.code import CodeSymbol

log = logging.getLogger(__name__)

DEFAULT_COMMITS = 100
MAX_TARGETS = 30  # symbols listed per commit; a sweeping commit lists the first files' only
MIN_BODY_CHARS = 40
TARGET_KINDS = ("class", "interface", "enum", "type", "function", "method", "constructor")
TRAILER = re.compile(r"^[A-Za-z-]+: .*$", re.MULTILINE)  # Co-Authored-By:, Signed-off-by:, ...
BOT_SUBJECT = re.compile(
    r"^(chore\(deps|build\(deps|chore\(deps-dev|Bump |Update dependency|chore\(release)", re.I
)
GIT_LOG_TIMEOUT_SECS = 120


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    body: str
    files: tuple[str, ...]


def parse_log(text: str) -> list[Commit]:
    """`git log --format=%x1e%H%x1f%s%x1f%b%x1d --name-only` output into commits."""
    commits = []
    for record in text.split("\x1e"):
        if "\x1d" not in record:
            continue
        head, names = record.split("\x1d", 1)
        sha, subject, body = (head.split("\x1f") + ["", ""])[:3]
        files = tuple(n.strip() for n in names.splitlines() if n.strip())
        commits.append(Commit(sha.strip(), subject.strip(), body.strip(), files))
    return commits


def readable(commit: Commit) -> bool:
    body = TRAILER.sub("", commit.body).strip()
    return len(body) >= MIN_BODY_CHARS and not BOT_SUBJECT.match(commit.subject)


def passages_of(commit: Commit) -> list[Passage]:
    body = TRAILER.sub("", commit.body).strip()
    parts = [commit.subject, *(p.strip() for p in re.split(r"\n\s*\n", body) if p.strip())]
    return [Passage(i, text) for i, text in enumerate(parts, 1)]


def targets_of(commit: Commit, symbols: list[CodeSymbol]) -> list[Target]:
    touched = set(commit.files)
    found = sorted(
        (s for s in symbols if s.file in touched and s.kind in TARGET_KINDS),
        key=lambda s: (s.file, s.line_start),
    )[:MAX_TARGETS]
    return [Target(f"T{i}", s.id, f"{s.qualified_name} ({s.file})") for i, s in enumerate(found, 1)]


def note_text(commit: Commit, m: Mined) -> str:
    text = f'{m.text}\n\nFrom commit {commit.sha[:12]} "{commit.subject}": "{m.quote}"'
    if m.verdict == "absent":
        text += "\n(The check did not find this statement in the commit message: read it first.)"
    return text


def read_commits(cfg: Config, url: str, ref: str | None, sha: str, limit: int) -> list[Commit]:
    store = repo_store.store_path(cfg, url, ref)
    out = repo_store._run(
        [
            "-C",
            str(store),
            "log",
            "--no-merges",
            f"-n{limit}",
            "--format=%x1e%H%x1f%s%x1f%b%x1d",
            "--name-only",
            sha,
        ],
        home=store.parent,
        timeout=GIT_LOG_TIMEOUT_SECS,
    )
    return parse_log(out.stdout.decode("utf-8", errors="replace"))


async def mine_git_notes(
    cfg: Config,
    chat: ChatModel,
    graph: CodeGraphRepository,
    notes: AnnotationRepository,
    repo: dict[str, Any],
    *,
    limit: int = DEFAULT_COMMITS,
    dry_run: bool = False,
    actor: str = "git-notes",
) -> dict[str, Any]:
    """Read the last `limit` commits up to the indexed one and propose notes; with `dry_run`,
    report what would be proposed and create nothing."""
    url, ref, sha = repo["url"], repo["ref"], repo["indexed_sha"]
    token = await token_for(cfg, graph, url)
    await asyncio.to_thread(repo_store.ensure_store, cfg, url, ref, sha, token=token)
    commits = await asyncio.to_thread(read_commits, cfg, url, ref, sha, limit)
    symbols = await graph.symbols_in_repo(repo["id"])
    report: dict[str, Any] = {
        "commits": len(commits),
        "read": 0,
        "no_targets": 0,
        "proposed": 0,
        "absent": 0,
        "skipped": 0,
        "calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "notes": [],
    }
    for commit in commits:
        if not readable(commit):
            continue
        targets = targets_of(commit, symbols)
        if not targets:
            report["no_targets"] += 1
            continue
        report["read"] += 1
        context = f"The passages are one commit message of {url} ({commit.sha[:12]})."
        mined, usage = await mine_notes(chat, passages_of(commit), targets, context)
        for key in ("calls", "tokens_in", "tokens_out"):
            report[key] += usage[key]
        for m in mined:
            cited = f"From commit {commit.sha[:12]} "
            on_target = {"target_kind": "symbol", "repo_id": repo["id"], "target_ref": m.target.ref}
            existing = [
                *await notes.list(**on_target),
                *await notes.list(status="rejected", **on_target),
            ]
            if any(cited in n.text for n in existing):
                report["skipped"] += 1
                continue
            text = note_text(commit, m)
            report["notes"].append(
                {"target": m.target.ref, "commit": commit.sha[:12], "text": text}
            )
            report["absent"] += m.verdict == "absent"
            if dry_run:
                continue
            proposal = Proposal("symbol", m.target.ref, text=text, repo_id=repo["id"])
            await propose_annotation(
                cfg, graph, notes, proposal, actor, via="git", note_type=m.note_type
            )
            report["proposed"] += 1
    log.info("[git-notes] %s", {k: v for k, v in report.items() if k != "notes"})
    return report
