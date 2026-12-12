import json
import shutil
import subprocess

import pytest
from code_fakes import FakeAnnotations, FakeCodeGraph, ScriptedChat, sym
from git_fixture import git_commit, git_repo

from enigram.application.git_notes import (
    Commit,
    mine_git_notes,
    parse_log,
    passages_of,
    readable,
    targets_of,
)
from enigram.application.ports import ChatReply, ParsedGraph
from enigram.application.repo_store import ensure_store

URL = "https://github.com/org/app"
LINK = "src/link.ts"
WHY = (
    "/q/[slug] serves links from Redis by slug for 24 h, and the update handler\n"
    "never touched that key, so an edited link kept redirecting.\n\n"
    "Delete the key on update."
)
UPDATE = sym("updateLink", kind="function", file=LINK)
LINK_TYPE = sym("Link", kind="type", file=LINK, lines=(7, 9))
OTHER = sym("other", kind="function", file="src/other.ts")
COLUMN = sym("link.slug", kind="column", file=LINK)


def commit(subject="fix: drop the cache", body=WHY, files=(LINK,)):
    return Commit("a" * 40, subject, body, tuple(files))


def test_parse_log_reads_subject_body_and_files():
    text = (
        "\x1eabc\x1ffix: x\x1fline one\n\nline two\x1d\n\nsrc/a.ts\nsrc/b.ts\n"
        "\x1edef\x1fchore\x1f\x1d\n"
    )

    commits = parse_log(text)

    assert commits[0] == Commit("abc", "fix: x", "line one\n\nline two", ("src/a.ts", "src/b.ts"))
    assert commits[1] == Commit("def", "chore", "", ())


def test_only_commits_with_a_body_and_not_from_a_bot_are_read():
    assert readable(commit())
    assert not readable(commit(body="Short.\n\nCo-Authored-By: someone <a@b.c>"))
    assert not readable(commit(subject="chore(deps): bump multer from 2.0.1 to 2.0.2"))
    assert not readable(commit(subject="Bump next from 16.4.2 to 16.4.5"))


def test_passages_are_the_subject_then_paragraphs_without_trailers():
    body = WHY + "\n\nCo-Authored-By: someone <a@b.c>"

    texts = [p.text for p in passages_of(commit(body=body))]

    assert texts[0] == "fix: drop the cache"
    assert texts[2] == "Delete the key on update."
    assert len(texts) == 3


def test_targets_are_the_code_symbols_in_the_touched_files():
    targets = targets_of(commit(), [OTHER, LINK_TYPE, COLUMN, UPDATE])

    assert [(t.label, t.ref) for t in targets] == [("T1", UPDATE.id), ("T2", LINK_TYPE.id)]


def reply(payload):
    return ChatReply(json.dumps(payload), [], "stop", 50, 10, 0.1)


EXTRACT = {
    "notes": [
        {
            "passage": 2,
            "quote": "serves links from Redis by slug for 24 h",
            "target": "T1",
            "text": "Links are served from Redis for 24 h; an update must delete the key.",
            "note_type": "expected_behavior",
        }
    ]
}


@pytest.fixture
def repo(cfg, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    source = git_repo(tmp_path / "source", {LINK: "export function updateLink() {}\n"})
    git_commit(
        source, {LINK: "export function updateLink() { del() }\n"}, f"fix: drop the cache\n\n{WHY}"
    )
    git_commit(
        source,
        {"README.md": "x\n"},
        "docs: readme\n\nA longer body that touches no indexed code at all.",
    )
    sha = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    ensure_store(cfg, URL, None, sha, source=f"file://{source}")
    graph = FakeCodeGraph(ParsedGraph([UPDATE, LINK_TYPE], [], [], {}))
    graph.repos[1]["indexed_sha"] = sha
    return graph


async def test_a_commit_message_becomes_a_proposed_note_once(cfg, repo):
    notes = FakeAnnotations()
    chat = ScriptedChat([reply(EXTRACT), reply({"verdicts": ["supported"]})])
    row = await repo.get_repo(URL, None)

    report = await mine_git_notes(cfg, chat, repo, notes, row)

    assert (report["commits"], report["read"], report["no_targets"]) == (3, 1, 1)
    assert (report["proposed"], report["tokens_in"]) == (1, 100)
    [note] = await notes.list()
    assert (note.status, note.via, note.by, note.note_type) == (
        "proposed",
        "git",
        "git",
        "expected_behavior",
    )
    assert note.target_ref == UPDATE.id
    assert "From commit " in note.text and '"serves links from Redis by slug for 24 h"' in note.text

    again = ScriptedChat([reply(EXTRACT), reply({"verdicts": ["supported"]})])
    report = await mine_git_notes(cfg, again, repo, notes, row)

    assert (report["proposed"], report["skipped"]) == (0, 1)
    assert len(await notes.list()) == 1


async def test_dry_run_creates_nothing_and_flags_unconfirmed(cfg, repo):
    notes = FakeAnnotations()
    chat = ScriptedChat([reply(EXTRACT), reply({"verdicts": ["absent"]})])

    report = await mine_git_notes(
        cfg, chat, repo, notes, await repo.get_repo(URL, None), dry_run=True
    )

    assert (report["proposed"], report["absent"], len(report["notes"])) == (0, 1, 1)
    assert "read it first" in report["notes"][0]["text"]
    assert await notes.list() == []
