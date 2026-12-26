"""POST /check-change, and the GitHub Action's script against a real git repository and server."""

import json
import os
import runpy
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from code_fakes import FakeAnnotations, FakeCodeGraph, FakeDecider, noul
from fastapi.testclient import TestClient
from git_fixture import git_commit, git_repo
from test_api import LAPTOP_KEY, _bearer, _deps, fake_memory  # noqa: F401
from test_change_check import DISCOUNT, DROP_CHECK, TAX
from test_query import FakeRag
from test_worker import FakeJobStore

from enigram.adapters.driven import lightrag_engine
from enigram.adapters.driving import http_api as api
from enigram.application.change_check import parse_diff
from enigram.application.ports import ParsedGraph
from enigram.config import Config

SCRIPT = Path(__file__).parents[3] / "tools/check-change/check.py"
URL = "https://github.com/org/app"
HIT = {"note_id": 3, "symbol": "src/a.ts#f", "text": "Never\n::error::x 100%", "p": 0.9}


@pytest.fixture
def client(clean_env, pg_cfg, fake_memory, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ENIGRAM_API_KEYS", f"laptop-a:{LAPTOP_KEY}")
    monkeypatch.setattr(lightrag_engine, "build_rag", lambda cfg, **kw: FakeRag())
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "100")
    cfg, store, notes = Config.from_env(clean_env), FakeJobStore(), FakeAnnotations()
    deps = _deps(cfg, store, fake_memory)

    async def new_code_graph(s):
        return FakeCodeGraph(ParsedGraph([DISCOUNT, TAX], [], [], {}))

    async def new_annotations(s):
        return notes

    deps.new_code_graph, deps.new_annotations = new_code_graph, new_annotations
    deps.decider = lambda: FakeDecider({"conflict": noul(0.95)})
    with TestClient(api.create_app(cfg, deps)) as client:
        client.headers.update(_bearer(LAPTOP_KEY))
        note = {"target_kind": "symbol", "target_ref": DISCOUNT.id, "repo": 1}
        client.post("/annotations", json={**note, "text": "Never above 30%."})
        yield client, store


def test_the_route_answers_like_the_mcp_tool(client):
    client, _ = client
    found = client.post("/check-change", json={"diff": DROP_CHECK, "repo": URL}).json()
    assert [(v["note_id"], v["text"]) for v in found["violations"]] == [(1, "Never above 30%.")]
    assert (found["symbols"], found["checked"]) == ([DISCOUNT.id], 1)


def test_the_route_refuses_what_it_cannot_check(client, monkeypatch):
    client, store = client
    unknown = client.post("/check-change", json={"diff": DROP_CHECK, "repo": "https://x/y"})
    assert (unknown.status_code, unknown.json()["code"]) == (422, "repo_not_indexed")
    assert client.post("/check-change", json={"diff": "hello"}).status_code == 422

    async def used_up(*args):
        return 100

    monkeypatch.setattr(store, "tokens_today", used_up)
    assert client.post("/check-change", json={"diff": DROP_CHECK}).status_code == 429
    client.headers.pop("authorization")
    assert client.post("/check-change", json={"diff": DROP_CHECK}).status_code == 401


@pytest.fixture
def enigram():
    """A server that answers as told; `asked` keeps the requests."""
    state = {"status": 200, "answer": {}, "asked": [], "headers": {}}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            state["asked"].append((self.path, dict(self.headers), json.loads(body)))
            empty = {"symbols": [], "violations": [], "uncertain": [], "skipped": []}
            reply = {**empty, "checked": 0, "not_checked": 0, **state["answer"]}
            self.send_response(state["status"])
            for name, value in state["headers"].items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def run(tmp_path, enigram):
    """Runs the script in a repository whose pull request changes src/a.ts."""
    same = "export const same = 1\n" * 5
    repo = git_repo(tmp_path / "repo", {"README.md": "x"})
    base = git_commit(repo, {"src/a.ts": "export const a = 1\n", "src/moved.ts": same}, "base")
    changes = {"src/a.ts": "export const a = 2\n", "src/moved.ts": None, "src/new.ts": same}
    head = git_commit(repo, changes, "change")
    report = tmp_path / "summary.md"

    def go(**env):
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPT)],
            cwd=repo,
            capture_output=True,
            text=True,
            env={
                "PATH": os.environ["PATH"],
                "ENIGRAM_URL": enigram["url"] + "/",
                "ENIGRAM_KEY": "k-1",
                "ENIGRAM_REPO": URL,
                "BASE_SHA": base,
                "HEAD_SHA": head,
                "GITHUB_STEP_SUMMARY": str(report),
                **env,
            },
        )
        assert "Traceback" not in done.stderr, done.stderr
        assert "k-1" not in done.stdout + done.stderr
        return done.returncode, done.stdout, report.read_text() if report.exists() else ""

    return go


def test_the_diff_is_sent_and_a_clean_change_passes(run, enigram):
    code, out, report = run(ENIGRAM_WORKSPACE="team")
    ((path, headers, body),) = enigram["asked"]
    assert path == "/check-change"
    assert (headers["Authorization"], headers["X-Enigram-Workspace"]) == ("Bearer k-1", "team")
    assert (body["repo"], body["ref"]) == (URL, None)
    assert "-export const a = 1" in body["diff"]
    assert "moved.ts" not in body["diff"]  # only renamed: nothing to check
    assert code == 0 and "::" not in out
    assert "No verified note is broken" in report


@pytest.mark.parametrize(
    ("strict", "code", "kind"), [("false", 0, "warning"), ("true", 1, "error")]
)
def test_a_violation_warns_and_fails_only_when_asked(run, enigram, strict, code, kind):
    enigram["answer"] = {"violations": [{**HIT, "reason": "It <b>drops</b> it."}]}
    got, out, report = run(FAIL_ON_VIOLATION=strict)
    assert got == code
    [line] = [x for x in out.splitlines() if x.startswith("::")]  # the note's text starts none
    assert line.startswith(f"::{kind} file=src/a.ts::Breaks note#3: Never%0A::error::x 100%25")
    assert "note#3" in report and "&lt;b&gt;drops" in report


@pytest.mark.parametrize(("strict", "code"), [("false", 0), ("true", 1)])
def test_a_check_that_cannot_run_says_so(run, enigram, strict, code):
    enigram["status"], enigram["answer"] = 429, {"detail": "Daily token budget exhausted"}
    got, out, _ = run(FAIL_ON_VIOLATION=strict)
    assert got == code
    assert "could not check this change: Enigram answered 429. Daily token budget" in out
    assert run(ENIGRAM_URL="http://127.0.0.1:1", FAIL_ON_VIOLATION=strict)[0] == code
    assert "fetch-depth" in run(BASE_SHA="0" * 40, FAIL_ON_VIOLATION=strict)[1]


def test_the_key_does_not_follow_a_redirect(run, enigram):
    enigram["status"], enigram["headers"] = 302, {"Location": enigram["url"] + "/elsewhere"}
    _, out, _ = run()
    assert "Enigram answered 302" in out
    assert len(enigram["asked"]) == 1


def test_a_fork_without_the_key_and_a_push_are_not_checked(run, enigram):
    assert run(ENIGRAM_KEY="")[0] == 0
    assert run(BASE_SHA="", HEAD_SHA="")[0] == 0
    assert enigram["asked"] == []


def test_a_large_diff_is_cut_between_files_only():
    parts = runpy.run_path(str(SCRIPT))["parts"]
    head = "diff --git a/{0} b/{0}\n--- a/{0}\n+++ b/{0}\n"
    hunk = "@@ -1 +1 @@\n-a\n+" + "b" * 90_000 + "\n"
    sent, too_large = parts("".join(head.format(n) + hunk for n in "xyz"))
    assert [p.count("diff --git") for p in sent] == [2, 1] and too_large == []

    # Hunks of one file may change one symbol, so they are never judged apart.
    assert parts(head.format("big") + hunk * 3) == ([], ["a/big b/big"])
    new = "diff --git a/n b/n\nnew file mode 100644\n--- /dev/null\n+++ b/n\n"
    assert parts(new + hunk * 3) == ([], [])


@pytest.mark.parametrize(("strict", "code"), [("false", 0), ("true", 1)])
def test_notes_over_the_limit_are_no_pass_when_strict(run, enigram, strict, code):
    enigram["answer"] = {"not_checked": 4}
    got, out, _ = run(FAIL_ON_VIOLATION=strict)
    assert got == code and "4 notes were over the limit" in out


def test_doubts_from_before_the_change_are_only_counted(run, enigram):
    enigram["answer"] = {"unsure_before": 2}
    got, out, report = run(FAIL_ON_VIOLATION="true")
    assert got == 0 and "::" not in out
    assert "2 notes got no clear verdict, but neither did the code before this change" in report


def test_code_that_differs_from_the_index_is_a_warning(run, enigram):
    drift = {"file": "src/a.ts", "line": 1, "symbol": "a", "reason": "x"}
    enigram["answer"] = {"skipped": [drift, {**drift, "symbol": None}]}
    got, out, _ = run(FAIL_ON_VIOLATION="true")
    assert got == 0 and "did not check 1 changed symbols" in out


def test_a_pull_request_cannot_hide_a_change(run, enigram, tmp_path):
    """Neither as binary in .gitattributes nor behind a line break that git does not know."""
    repo = tmp_path / "repo"
    changes = {".gitattributes": "*.ts -diff\n", "src/a.ts": "// x\ry\x0cz\nexport const a = 3\n"}
    run(HEAD_SHA=git_commit(repo, changes, "hide"))
    ((_, _, body),) = enigram["asked"]
    (hunk,) = [h for h in parse_diff(body["diff"]) if h.file == "src/a.ts"]
    assert hunk.lines == ("-export const a = 1", "+// x\ry\x0cz", "+export const a = 3")
