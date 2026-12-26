import dataclasses
import json
import shutil
import tracemalloc

import pytest
from code_fakes import (
    SHA,
    FakeCodeGraph,
    FakeEmbedder,
    ScriptedChat,
    agent_graph,
    answer_reply,
    sym,
    tool_reply,
)

from enigram.application import code_agent
from enigram.application.code_agent import (
    AGENT_MAX_REPOS,
    TOOLS,
    CodeAgentTools,
    answer_with_agent,
    cited_code,
    system_prompt,
)
from enigram.application.code_embeddings import embed_repo
from enigram.application.code_query import count_tokens
from enigram.application.code_summary import TRUNCATED
from enigram.application.ports import ParsedGraph
from enigram.application.repo_store import store_path
from enigram.domain.budget import BudgetExceeded
from enigram.domain.code import CodeEdge, CodeEntrypoint, FlowSummary, parse_code_citations
from enigram.domain.errors import EnigramError, NotFound

URL = "https://github.com/org/app"
CONTROLLER = "src/app.controller.ts#AppController.find"
FINAL = (
    f"Only admins: the controller is guarded by RolesGuard src/app.controller.ts:7-17@{SHA[:12]}."
)


class FakeGit:
    """GitTools stand-in: read_file returns numbered lines of `files`, grep echoes."""

    def __init__(self, files=None, lines=100):
        self.files = files or {"src/app.controller.ts": "@Roles('admin')\nexport class X {}\n"}
        self.lines = lines
        self.opened = []

    def __call__(self, root, sha):
        self.opened.append((root, sha))
        return self

    def line_count(self, path):
        return self.lines if path in self.files else None

    def run(self, name, args):
        if name == "read_file":
            lines = self.files.get(args["path"], "").splitlines()
            return "\n".join(f"{n}: {line}" for n, line in enumerate(lines, 1)) or "not a file"
        return f"grep {args['pattern']}"


@pytest.fixture
def graph(cfg):
    graph = FakeCodeGraph(agent_graph())
    graph.stored[(1, CONTROLLER, "flow")] = FlowSummary(
        CONTROLLER, "flow", "GET /users/:id loads one of the users through AppService.find.", ()
    )
    (store_path(cfg, URL, None)).mkdir(parents=True)
    (store_path(cfg, URL, None) / "HEAD").write_text("ref: refs/heads/main\n")
    return graph


def _tools(cfg, graph, **kw):
    return CodeAgentTools(cfg, graph, list(graph.repos.values()), **kw)


def _args(**kw):
    return json.dumps(kw)


async def test_graph_first_then_read_then_answer(cfg, graph):
    git = FakeGit()
    chat = ScriptedChat(
        [
            tool_reply(("search_code", _args(query="Who may load users?"))),
            tool_reply(("find_symbol", _args(name="AppController"))),
            tool_reply(
                ("read_file", _args(repo="org-app", path="src/app.controller.ts", start=1, end=2))
            ),
            answer_reply(FINAL),
        ]
    )

    result = await answer_with_agent(cfg, chat, graph, "Who may load users?", open_git=git)

    assert result.mode == "enigram-agent" and result.found
    assert result.answer == FINAL.removesuffix(".") + " [code]."  # the origin tag
    assert [s.citation for s in result.sources] == [f"src/app.controller.ts:7-17@{SHA[:12]}"]
    assert [(s.origin, s.target) for s in result.sources] == [
        ("code", "1:src/app.controller.ts#AppController")  # innermost graph hit covering 7-17
    ]
    assert result.extra["origins"] == {"code": 1} and result.extra["notes"] == []
    assert result.extra["tool_calls"] == 3
    assert result.extra["diagnostics"] == {
        "graph_first": True,
        "graph_hits": result.extra["diagnostics"]["graph_hits"],
        "read_calls": 1,
        "reads_on_graph_lines": 1,
        "repos_touched": ["org-app"],
        "semantic_hits": 0,  # no embedder
        "semantic_error": None,
        "turns": 4,
    }
    assert result.extra["diagnostics"]["graph_hits"] >= 1
    assert "org-app 70ae60dbb609" in chat.calls[0]["messages"][0]["content"]
    assert result.extra["repos"] == {SHA[:12]: "org-app"}
    assert git.opened == [(store_path(cfg, URL, None), SHA)]
    search_out = chat.calls[1]["messages"][-1]["content"]
    assert search_out.startswith("repo=org-app AppController.find (method) src/app.controller.ts:")
    assert "loads one of the users" in search_out
    assert chat.calls[0]["tools"] == TOOLS and chat.calls[0]["temperature"] == 0.0


async def test_read_before_a_graph_hit_is_refused_and_the_loop_goes_on(cfg, graph):
    chat = ScriptedChat(
        [
            tool_reply(("read_file", _args(repo=URL, path="src/app.controller.ts"))),
            answer_reply(FINAL),
        ]
    )

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit())

    refusal = chat.calls[1]["messages"][-1]["content"]
    assert refusal.startswith("repo org-app is not in scope for this question")
    assert "call search_code/find_symbol/entrypoint_flow first" in refusal
    assert result.extra["diagnostics"]["graph_first"] is False
    assert result.extra["diagnostics"]["read_calls"] == 0


async def test_an_empty_graph_result_opens_every_repo_for_reading(cfg, graph):
    tools = _tools(cfg, graph, open_git=FakeGit())
    path = {"repo": "org-app", "path": "src/app.controller.ts"}

    assert "not in scope" in await tools.run("read_file", path)  # no graph call yet
    assert (await tools.run("search_code", {"query": "zzzz qqqq"})).startswith("no matches")
    out = await tools.run("read_file", path)

    assert out.split("\n")[1] == "1: @Roles('admin')"
    assert tools.diagnostics()["reads_on_graph_lines"] == 0  # no graph result pointed there


async def test_a_selected_repo_is_in_scope_and_omitting_repo_picks_it(cfg, graph):
    repo = graph.repos[1]
    tools = _tools(cfg, graph, selected=repo, open_git=FakeGit())

    assert (await tools.run("grep", {"pattern": "Roles"})) == "grep Roles"
    assert tools.diagnostics()["repos_touched"] == ["org-app"]


async def test_at_most_three_repositories_are_read(cfg):
    graph = FakeCodeGraph()
    for name in "abcd":
        url = f"https://github.com/org/{name}"
        await graph.replace_repo(url, None, SHA, [], agent_graph())
        store_path(cfg, url, None).mkdir(parents=True)
        (store_path(cfg, url, None) / "HEAD").write_text("x")
    tools = _tools(cfg, graph, open_git=FakeGit())
    await tools.run("search_code", {"query": "zzzz qqqq"})  # the graph finds nothing

    outs = [await tools.run("grep", {"repo": f"org-{n}", "pattern": "x"}) for n in "abcd"]

    assert outs[:AGENT_MAX_REPOS] == ["grep x"] * 3
    assert outs[3] == "at most 3 repositories per question; already reading org-a, org-b, org-c"
    assert (await tools.run("grep", {"repo": "org-a", "pattern": "y"})) == "grep y"


async def test_find_symbol_prints_decorators_guards_and_wiring(cfg, graph):
    tools = _tools(cfg, graph)

    method = await tools.run("find_symbol", {"name": "AppController.find"})
    module = await tools.run("find_symbol", {"name": "AppModule", "repo": f"{URL}.git"})
    config = await tools.run("find_symbol", {"name": "default", "repo": "org-app"})

    assert method.splitlines()[0].startswith("repo=org-app AppController.find (method) ")
    assert (
        "class decorators: @Roles('admin') @UseGuards(AuthGuard('jwt'), RolesGuard) "
        "@Controller('users')"
    ) in method
    assert f"class guarded_by: RolesGuard src/roles.guard.ts:1-5@{SHA[:12]}" in method
    assert "class guarded_by: AuthGuard (outside the repository)" in method
    assert "summary: GET /users/:id loads" in method
    assert "module_imports: MulterModule (outside the repository)" in module
    assert f"provides: AppService src/app.service.ts:1-20@{SHA[:12]}" in module
    assert "provides_config: namespace 'auth'" in config
    assert (1, "src/roles.guard.ts") in tools.graph_lines  # reading the guard counts as on-graph


async def test_read_file_starts_with_the_citation_of_its_lines(cfg, graph):
    class Slice(FakeGit):
        def run(self, name, args):
            return "8: a\n9: b\n… lines 10-20 not shown" if name == "read_file" else "x"

    tools = CodeAgentTools(cfg, graph, await graph.list_repos(), open_git=Slice())
    await tools.run("search_code", {"query": "find"})
    args = {"repo": "org-app", "path": "./src/app.controller.ts", "start": 8, "end": 9}

    head, *rest = (await tools.run("read_file", args)).split("\n")

    assert head == f"src/app.controller.ts:8-9@{SHA[:12]}"
    assert parse_code_citations(head) and rest == ["8: a", "9: b", "… lines 10-20 not shown"]

    missing = CodeAgentTools(cfg, graph, await graph.list_repos(), open_git=FakeGit())
    await missing.run("search_code", {"query": "find"})
    problem = await missing.run("read_file", {"repo": "org-app", "path": "src/nope.ts"})
    assert problem == "not a file"  # a problem gets no citation


async def test_entrypoint_flow(cfg, graph):
    tools = _tools(cfg, graph)

    flow = await tools.run("entrypoint_flow", {"route": "What does GET /users/:id do?"})

    assert "[http_route GET /users/:id]" in flow
    assert "flow: GET /users/:id loads one of the users" in flow
    assert (await tools.run("entrypoint_flow", {"route": "nightly"})).startswith(
        "no entry point matches"
    )


async def test_ambiguous_and_unknown_names(cfg, graph):
    tools = _tools(cfg, graph)

    ambiguous = await tools.run("find_symbol", {"name": "find"})
    assert ambiguous.startswith("2 symbols match find; pass the qualified name:")
    assert "AppController.find" in ambiguous and "AppService.find" in ambiguous
    assert await tools.run("find_symbol", {"name": "Nope", "repo": "org-app"}) == (
        "no symbol named Nope in org-app"
    )
    assert (await tools.run("search_code", {"query": "zzzz qqqq"})).startswith("no matches")
    assert (await tools.run("find_symbol", {"name": "x", "repo": "org-other"})).startswith(
        "no indexed repository 'org-other'"
    )
    assert await tools.run("find_symbol", {}) == "missing argument 'name'"
    assert await tools.run("rm", {}) == "unknown tool 'rm'"


async def test_two_refs_of_one_repo_need_the_ref(cfg, graph):
    await graph.replace_repo(URL, "dev", SHA, [], agent_graph())
    tools = _tools(cfg, graph)

    out = await tools.run("find_symbol", {"name": "AppModule", "repo": "org-app"})
    assert (
        out
        == "org-app matches several repositories (org-app, org-app@dev); pass one of these names"
    )
    assert "repo=org-app@dev AppModule" in await tools.run(
        "find_symbol", {"name": "AppModule", "repo": "org-app@dev"}
    )


async def test_missing_store_is_reported(cfg, graph):
    (store_path(cfg, URL, None) / "HEAD").unlink()
    tools = _tools(cfg, graph, selected=graph.repos[1], open_git=FakeGit())

    out = await tools.run("read_file", {"repo": "org-app", "path": "src/a.ts"})
    assert out == f"repository store missing; re-run enigram repo {URL}"


async def test_secrets_in_graph_output_are_redacted(cfg, graph):
    graph.stored[(1, CONTROLLER, "flow")] = FlowSummary(
        CONTROLLER, "flow", "Signs with key AKIAABCDEFGHIJKLMNOP for users.", ()
    )
    out = await _tools(cfg, graph).run("search_code", {"query": "users key"})
    assert "AKIA" not in out and "[REDACTED]" in out


async def test_budget_exhaustion_answers_without_tools(cfg, graph):
    chat = ScriptedChat(
        [tool_reply(("search_code", _args(query="users"))), answer_reply("Unknown. [no-context]")]
    )

    result = await answer_with_agent(cfg, chat, graph, "q", max_tool_calls=1)

    assert result.extra["budget_exhausted"] is True
    assert chat.calls[1]["tools"] is None
    assert result.found is False and result.answer == "Unknown."


async def test_cached_answers_skip_the_model(cfg, graph, tmp_path):
    first = ScriptedChat([answer_reply(FINAL)])
    a = await answer_with_agent(cfg, first, graph, "q", cache_dir=tmp_path / "c", model="m")

    b = await answer_with_agent(
        cfg, ScriptedChat([]), graph, "q", cache_dir=tmp_path / "c", model="m"
    )

    assert b.answer == a.answer and b.extra["diagnostics"] == a.extra["diagnostics"]
    assert b.sources == a.sources


async def test_unknown_repo_or_empty_graph_raise_before_any_model_call(cfg, graph):
    with pytest.raises(EnigramError, match="https://github.com/org/x is not indexed"):
        await answer_with_agent(
            cfg, ScriptedChat([]), graph, "q", repo_url="https://github.com/org/x"
        )
    with pytest.raises(EnigramError, match="No repository indexed"):
        await answer_with_agent(cfg, ScriptedChat([]), FakeCodeGraph(), "q")


def test_tool_set_schemas_and_prompt_stay_small():
    names = [t["function"]["name"] for t in TOOLS]
    assert names == ["search_code", "find_symbol", "entrypoint_flow", "read_file", "grep"]
    # Resent on every turn: tiktoken before this iteration 677 (8 tools) and 233; Phase 2 adds
    # the team-notes sentence (257); Phase 3 the note-outside-the-repo sentence (299); plan item
    # 11 the weight of a note by its type (334).
    assert count_tokens(json.dumps(TOOLS)) <= 440
    assert count_tokens(system_prompt([f"org-app {SHA[:12]}"])) <= 340


async def test_system_prompt_lists_the_indexed_repos(cfg, graph):
    await graph.replace_repo(URL, "dev", "b" * 40, [], agent_graph())
    chat = ScriptedChat([answer_reply(FINAL)])

    await answer_with_agent(cfg, chat, graph, "q")

    system = chat.calls[0]["messages"][0]["content"]
    assert f"org-app {SHA[:12]}; org-app@dev bbbbbbbbbbbb" in system


async def test_removed_tools_are_unknown(cfg, graph):
    tools = _tools(cfg, graph)
    for name in ("callers", "callees", "list_repos"):
        assert await tools.run(name, {"symbol": "x"}) == f"unknown tool {name!r}"


async def test_search_code_returns_at_most_six_short_rows(cfg):
    from code_fakes import sym

    base = agent_graph()
    many = [
        sym(f"Users{i}.load", body="users " * 60, signature="load(): " + "x" * 200)
        for i in range(8)
    ]
    graph = FakeCodeGraph(base.__class__(many, [], [], {}))

    out = await _tools(cfg, graph).run("search_code", {"query": "users"})

    rows = out.splitlines()
    assert len(rows) == code_agent.SEARCH_MAX_HITS == 6
    assert all(len(r.split(" — ", 1)[1]) <= code_agent.SNIPPET_CHARS + 1 for r in rows)


async def test_grep_is_clipped_to_twenty_hits(cfg, graph):
    class ManyHits(FakeGit):
        def run(self, name, args):
            hits = [f"src/a.ts:{n}:x" for n in range(1, int(args["pattern"]) + 1)]
            return "\n".join(hits) + ("\n… stopped at 50 hits" if len(hits) > 20 else "")

    tools = _tools(cfg, graph, selected=graph.repos[1], open_git=ManyHits())

    many = await tools.run("grep", {"pattern": "30"})
    few = await tools.run("grep", {"pattern": "3"})

    assert many.splitlines()[-1] == "… 10 more hits; narrow the pattern or add a glob"
    assert len(many.splitlines()) == 21
    assert few == "src/a.ts:1:x\nsrc/a.ts:2:x\nsrc/a.ts:3:x"


async def test_entrypoint_flow_clips_long_flows_and_many_entries(cfg, graph):
    graph.stored[(1, CONTROLLER, "flow")] = FlowSummary(CONTROLLER, "flow", "step " * 400, ())
    base = graph.graphs[1]
    extra = [CodeEntrypoint(CONTROLLER, "event", "users.sync", "nest") for _ in range(4)]
    graph.graphs[1] = base.__class__(base.symbols, base.edges, [*base.entrypoints, *extra], {})
    tools = _tools(cfg, graph)

    one = await tools.run("entrypoint_flow", {"route": "GET /users/:id"})
    many = await tools.run("entrypoint_flow", {"route": "users.sync"})

    flow = one.split("flow: ", 1)[1]
    assert flow.endswith(TRUNCATED.strip()) and len(flow) <= code_agent.FLOW_MAX_CHARS + 20
    assert many.count("[event users.sync]") == 3
    assert many.endswith("… 1 more entry points match; pass a more specific route")


async def test_turns_are_counted_and_the_cache_key_is_versioned(cfg, graph, tmp_path, monkeypatch):
    chat = ScriptedChat(
        [
            tool_reply(("search_code", _args(query="users"))),
            tool_reply(("find_symbol", _args(name="AppController"))),
            answer_reply(FINAL),
        ]
    )
    cache = tmp_path / "cache"

    first = await answer_with_agent(cfg, chat, graph, "q", cache_dir=cache)
    monkeypatch.setattr(code_agent, "AGENT_VERSION", "other")
    again = ScriptedChat([answer_reply("Other answer.")])
    second = await answer_with_agent(cfg, again, graph, "q", cache_dir=cache)

    assert first.extra["diagnostics"]["turns"] == 3
    # a miss, not a hit
    assert again.replies == [] and second.answer == "Other answer [unsupported]."
    assert len(list(cache.iterdir())) == 2


async def test_the_embedder_and_a_re_index_change_the_cache_key(cfg, graph, tmp_path):
    cache = tmp_path / "cache"
    await answer_with_agent(cfg, ScriptedChat([answer_reply(FINAL)]), graph, "q", cache_dir=cache)
    again = ScriptedChat([answer_reply("With vectors.")])
    second = await answer_with_agent(
        cfg, again, graph, "q", cache_dir=cache, embedder=FakeEmbedder()
    )
    # a miss, not the full-text-only answer
    assert second.answer == "With vectors [unsupported]."
    graph.repos[1]["indexed_at"] = "2026-11-04T10:00:00+00:00"  # same SHA, indexed again
    third = await answer_with_agent(
        cfg,
        ScriptedChat([answer_reply("Re-indexed.")]),
        graph,
        "q",
        cache_dir=cache,
        embedder=FakeEmbedder(),
    )
    assert third.answer == "Re-indexed [unsupported]." and len(list(cache.iterdir())) == 3


async def test_a_failed_graph_call_does_not_open_the_fallback(cfg, graph):
    tools = _tools(cfg, graph, open_git=FakeGit())
    path = {"repo": "org-app", "path": "src/app.controller.ts"}

    assert await tools.run("search_code", {}) == "missing argument 'query'"
    assert (await tools.run("find_symbol", {"name": "X", "repo": "typo"})).startswith(
        "no indexed repository"
    )

    assert "not in scope" in await tools.run("read_file", path)


async def test_the_selected_repo_respects_the_ref(cfg, graph):
    await graph.replace_repo(URL, "eval-v1", "b" * 40, [], agent_graph())
    store_path(cfg, URL, "eval-v1").mkdir(parents=True)
    (store_path(cfg, URL, "eval-v1") / "HEAD").write_text("x")
    git = FakeGit()

    pinned = ScriptedChat([tool_reply(("grep", _args(pattern="x"))), answer_reply(FINAL)])
    result = await answer_with_agent(
        cfg, pinned, graph, "q", repo_url=URL, repo_ref="eval-v1", open_git=git
    )
    assert result.extra["diagnostics"]["repos_touched"] == ["org-app@eval-v1"]
    assert git.opened == [
        (store_path(cfg, URL, "eval-v1"), "b" * 40),  # the pinned sha
        (store_path(cfg, URL, None), SHA),  # the answer cites the other ref: checked there
    ]
    by_name = ScriptedChat([answer_reply(FINAL)])
    await answer_with_agent(cfg, by_name, graph, "q", repo_url="org-app@eval-v1")

    with pytest.raises(
        EnigramError, match="indexed at several refs \\(org-app, org-app@eval-v1\\)"
    ):
        await answer_with_agent(cfg, ScriptedChat([]), graph, "q", repo_url=URL)
    with pytest.raises(EnigramError, match=r"https://github.com/org/app \(main\) is not indexed"):
        await answer_with_agent(cfg, ScriptedChat([]), graph, "q", repo_url=URL, repo_ref="main")
    assert by_name.replies == []  # resolved by name, answered


# --- annotations -------------------------------------------------------------------------------

CLASS = "src/app.controller.ts#AppController"


async def _note(cfg, graph, notes, target=CLASS, text="Only the admin team may load users.", **kw):
    from enigram.application.annotations import NewAnnotation, create_annotation

    new = NewAnnotation("symbol", target, text, 1, **kw)
    return await create_annotation(cfg, graph, notes, new, "alice")


async def test_notes_appear_in_search_and_find_symbol(cfg, graph):
    from code_fakes import FakeAnnotations

    notes = FakeAnnotations()
    await _note(cfg, graph, notes, target=CONTROLLER, text="Route is admin only.")
    await _note(cfg, graph, notes, text="The class is behind RolesGuard.")
    await _note(cfg, graph, notes, target=CONTROLLER, text="A proposal.", proposed=True)
    tools = _tools(cfg, graph, notes=notes)

    search_out = await tools.run("search_code", {"query": "users"})
    find_out = await tools.run("find_symbol", {"name": "AppController.find"})

    row = next(line for line in search_out.splitlines() if "AppController.find" in line)
    assert " — " in row and " · note#1 [technical, verified by alice " in row  # after the snippet
    assert '"Route is admin only."' in row and "A proposal" not in search_out
    assert "notes:\n- note#1 [technical, verified by alice" in find_out
    assert "- class note#2 [technical, verified by alice" in find_out
    assert set(tools.notes_seen) == {1, 2}

    plain = _tools(cfg, graph)  # no notes repository: rows as before
    assert " · note#" not in await plain.run("search_code", {"query": "users"})


async def test_cited_note_becomes_a_human_source_and_a_tag(cfg, graph):
    from code_fakes import FakeAnnotations

    notes = FakeAnnotations()
    await _note(cfg, graph, notes)
    answer = FINAL + " The team says only admins may load users note#1. A made-up one note#99."
    chat = ScriptedChat(
        [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(answer)]
    )

    result = await answer_with_agent(cfg, chat, graph, "q", notes=notes)

    assert [(s.origin, s.citation, s.target) for s in result.sources] == [
        ("code", f"src/app.controller.ts:7-17@{SHA[:12]}", "1:" + CLASS),
        ("human", "note#1", "1"),
    ]
    assert result.answer == (
        FINAL.removesuffix(".") + " [code]. The team says only admins may load users note#1 "
        "[human]. A made-up one [unsupported]."  # a note no tool showed: removed
    )
    assert result.extra["origins"] == {"code": 1, "human": 1, "unsupported": 1}
    assert result.extra["notes"] == [
        {"id": 1, "status": "verified", "reason": None, "conflict": False}
    ]
    assert "⚠" not in result.answer
    assert "note#N" in chat.calls[0]["messages"][0]["content"]


@pytest.mark.parametrize(
    ("changes", "warning"),
    [
        ({"status": "needs_verification", "reason": "deps"}, "⚠ note#1 needs verification"),
        ({"conflict": True}, "⚠ note#1 is marked as conflicting with the code"),
    ],
)
async def test_flagged_or_conflicting_notes_add_a_warning(cfg, graph, changes, warning):
    from code_fakes import FakeAnnotations

    notes = FakeAnnotations()
    await _note(cfg, graph, notes)
    await notes.update(1, changes, "worker", "flagged")
    chat = ScriptedChat(
        [
            tool_reply(("find_symbol", _args(name="AppController"))),
            answer_reply("Only admins may load users, says the team note#1."),
        ]
    )

    result = await answer_with_agent(cfg, chat, graph, "q", notes=notes)

    assert result.answer.splitlines()[-1].startswith(warning)


async def test_a_note_change_misses_the_cache(cfg, graph, tmp_path):
    from code_fakes import FakeAnnotations

    notes = FakeAnnotations()
    await _note(cfg, graph, notes)
    cache = tmp_path / "cache"
    await answer_with_agent(
        cfg, ScriptedChat([answer_reply(FINAL)]), graph, "q", cache_dir=cache, notes=notes
    )
    hit = await answer_with_agent(cfg, ScriptedChat([]), graph, "q", cache_dir=cache, notes=notes)

    await notes.update(1, {"conflict": True}, "bob", "conflict")
    again = ScriptedChat([answer_reply("A different answer here.")])
    miss = await answer_with_agent(cfg, again, graph, "q", cache_dir=cache, notes=notes)

    assert hit.answer.startswith("Only admins") and again.replies == []
    assert miss.answer.startswith("A different answer")


async def test_agent_guard_abstains_and_is_cached(cfg, graph, tmp_path):
    from code_fakes import FakeDecider, noul

    assert code_agent.AGENT_VERSION == "3.15"
    cache = tmp_path / "cache"
    decider = FakeDecider({"answerable": noul(0.1)}, name="jev")
    chat = ScriptedChat(
        [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(FINAL)]
    )

    first = await answer_with_agent(cfg, chat, graph, "q", cache_dir=cache, decider=decider)
    second = await answer_with_agent(
        cfg,
        ScriptedChat([]),
        graph,
        "q",
        cache_dir=cache,
        decider=FakeDecider(error="unused", name="jev"),
    )

    assert (first.answer, first.found) == (code_agent_guarded(), False)
    assert first.extra["abstain_guard"]["action"] == "abstained"
    assert first.extra["abstain_guard"]["answer"].startswith("Only admins")
    # The evidence is the tool output the loop saw.
    ((state, _),) = decider.calls
    assert "AppController" in state["evidence"] and state["question"] == "q"
    assert (second.answer, second.found) == (first.answer, False)
    assert second.extra["abstain_guard"] == first.extra["abstain_guard"]


async def test_agent_guard_keeps_an_answerable_answer(cfg, graph):
    from code_fakes import FakeDecider, noul

    chat = ScriptedChat(
        [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(FINAL)]
    )
    result = await answer_with_agent(
        cfg, chat, graph, "q", decider=FakeDecider({"answerable": noul(0.9)})
    )
    assert result.found and result.answer.startswith("Only admins")
    assert result.extra["abstain_guard"] == {"answerable": 0.9, "action": "none"}
    assert result.extra["decisions"][0]["purpose"] == "abstain_guard"


def code_agent_guarded():
    from enigram.application.abstain import GUARDED_ANSWER

    return GUARDED_ANSWER


async def test_agent_cache_is_keyed_by_the_decider(cfg, graph, tmp_path):
    from code_fakes import FakeDecider, noul

    cache = tmp_path / "cache"
    script = [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(FINAL)]

    await answer_with_agent(cfg, ScriptedChat(list(script)), graph, "q", cache_dir=cache)

    class Jev(FakeDecider):
        name = "jev"

    guarded = await answer_with_agent(
        cfg,
        ScriptedChat(list(script)),
        graph,
        "q",
        cache_dir=cache,
        decider=Jev({"answerable": noul(0.1)}),
    )
    # The unguarded cached answer is not served once a guard is configured.
    assert guarded.extra["abstain_guard"]["action"] == "abstained"


async def test_agent_does_not_cache_when_the_guard_decision_failed(cfg, graph, tmp_path):
    from code_fakes import FakeDecider, noul

    cache = tmp_path / "cache"
    script = [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(FINAL)]

    failed = await answer_with_agent(
        cfg,
        ScriptedChat(list(script)),
        graph,
        "q",
        cache_dir=cache,
        decider=FakeDecider(error="jev down, judge down"),
    )
    retried = await answer_with_agent(
        cfg,
        ScriptedChat(list(script)),
        graph,
        "q",
        cache_dir=cache,
        decider=FakeDecider({"answerable": noul(0.1)}, name="jev"),
    )

    assert failed.extra["abstain_guard"]["action"] == "skipped"
    assert retried.extra["abstain_guard"]["action"] == "abstained"


# -- the semantic channel of search_code ---------------------------------------------------------


def _pager_graph():
    """A symbol only its summary describes, in words of three letters or fewer: the fake full
    text search (words longer than three letters) cannot find it, the vectors can."""
    from code_fakes import sym

    pager = sym("PageMaker.slice", file="src/pager.ts", body="slice(xs, n) { return xs; }")
    base = agent_graph()
    graph = FakeCodeGraph(base)
    graph.graphs[1] = base.__class__([*base.symbols, pager], base.edges, base.entrypoints, {})
    graph.stored[(1, pager.id, "symbol")] = FlowSummary(
        pager.id, "symbol", "Cut the set to one row per ask.", ()
    )
    return graph


async def test_search_code_finds_a_symbol_only_the_vectors_match(cfg):
    graph = _pager_graph()
    embedder = FakeEmbedder()
    await embed_repo(embedder, graph, 1)
    question = "cut the set to one row"

    plain = await _tools(cfg, graph).run("search_code", {"query": question})
    tools = _tools(cfg, graph, embedder=embedder)
    out = await tools.run("search_code", {"query": question})

    assert plain.startswith("no matches")
    assert out.splitlines()[0].startswith("repo=org-app PageMaker.slice (method)")
    assert tools.diagnostics()["semantic_hits"] > 0
    assert embedder.calls[-1] == ([question], "query")


async def test_search_code_falls_back_to_full_text_when_voyage_fails(cfg, graph):
    embedder = FakeEmbedder(error="Voyage embedding failed (fake-code-1): down")
    tools = _tools(cfg, graph, embedder=embedder)

    first = await tools.run("search_code", {"query": "users"})
    await tools.run("search_code", {"query": "users again"})

    assert "AppController.find" in first
    assert len(embedder.calls) == 1  # off for the rest of the question
    diagnostics = tools.diagnostics()
    assert diagnostics["semantic_error"].startswith("Voyage embedding failed")
    assert diagnostics["semantic_hits"] == 0


async def test_one_query_vector_per_distinct_query(cfg, graph):
    embedder = FakeEmbedder()
    await embed_repo(embedder, graph, 1)
    tools = _tools(cfg, graph, embedder=embedder)

    await tools.run("search_code", {"query": "users"})
    await tools.run("search_code", {"query": "users"})

    assert [c for c in embedder.calls if c[1] == "query"] == [(["users"], "query")]


async def test_an_answer_with_a_failed_query_embedding_is_not_cached(cfg, graph, tmp_path):
    def run():
        chat = ScriptedChat(
            [tool_reply(("search_code", _args(query="users"))), answer_reply(FINAL)]
        )
        return answer_with_agent(
            cfg,
            chat,
            graph,
            "Who may load a user?",
            cache_dir=tmp_path / "cache",
            open_git=FakeGit(),
            embedder=FakeEmbedder(error="Voyage embedding failed: down"),
        )

    result = await run()

    assert result.extra["diagnostics"]["semantic_error"]
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").iterdir())


async def test_a_chat_follow_up_carries_its_history_and_reports_each_tool(cfg, graph, tmp_path):
    # Plan item 8 (C1): the history sits between the system prompt and the question; the guard
    # reads the follow-up rewritten to stand alone; the cache keeps conversations apart.
    from code_fakes import FakeDecider, noul

    history = [
        {"role": "user", "content": "Who may call /users?"},
        {"role": "assistant", "content": "Only admins."},
    ]
    steps = []

    async def on_tool(name, args):
        steps.append((name, args["name"]))

    decider = FakeDecider({"answerable": noul(0.9)}, name="jev")
    chat = ScriptedChat(
        [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(FINAL)]
    )
    cache = tmp_path / "cache"
    result = await answer_with_agent(
        cfg,
        chat,
        graph,
        "And a normal user?",
        cache_dir=cache,
        decider=decider,
        history=history,
        on_tool=on_tool,
        guard_question="What does a normal user get from /users?",
    )

    sent = chat.calls[0]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert sent[1:3] == history and sent[3]["content"] == "And a normal user?"
    assert steps == [("find_symbol", "AppController")]
    ((state, _),) = decider.calls
    assert state["question"] == "What does a normal user get from /users?"
    assert state["evidence"].startswith("Earlier answers in this conversation:\nOnly admins.\n")
    assert "AppController" in state["evidence"]  # the tool output follows
    assert result.question == "And a normal user?"
    assert result.extra["standalone_question"] == "What does a normal user get from /users?"
    # The same question without the history is another answer, not the cached one.
    alone = ScriptedChat([answer_reply(FINAL)])
    await answer_with_agent(cfg, alone, graph, "And a normal user?", cache_dir=cache)
    assert len(alone.calls) == 1


# -- the agent route: documents and team notes as tools (unified agent loop, B2) ------------

REFUND_1 = "Refund Policy | 2 Rules > 2.1 Window | p.3-3 | #00004"
REFUND_2 = "Refund Policy | 3 Exceptions | p.5-5 | #00007"
DOCS_ANSWER = (
    "Refunds are allowed within 30 days [1]. Gift cards are never refunded [2]. "
    "The team rule says the same note#1. "
    f"The controller is guarded by RolesGuard src/app.controller.ts:7-17@{SHA[:12]}."
)


async def _entity_note(notes, text, note_type="business_rule", ref="Refund"):
    fields = {
        "target_kind": "entity",
        "target_ref": ref,
        "text": text,
        "note_type": note_type,
        "author": "alice",
        "owner": "alice",
        "status": "verified",
        "verified_by": "alice",
    }
    return await notes.create(fields, "alice")


def _refund_docs():
    from code_fakes import FakeDocs, doc_result

    first = doc_result(
        "refund window",
        ("refund-c00004-chunk-000", REFUND_1, "Customers may get a refund within 30 days."),
    )
    second = doc_result(
        "refund exceptions",
        ("refund-c00004-chunk-000", REFUND_1, "Customers may get a refund within 30 days."),
        ("refund-c00007-chunk-000", REFUND_2, "Gift cards are never refunded."),
    )
    return FakeDocs({"refund window": first, "refund exceptions": second})


async def test_the_agent_route_searches_documents_notes_and_code_and_cites_each(cfg, graph):
    from code_fakes import FakeAnnotations

    notes = FakeAnnotations()
    await _entity_note(notes, "Refunds only within 30 days.")
    docs = _refund_docs()
    chat = ScriptedChat(
        [
            tool_reply(("search_documents", _args(query="refund window"))),
            tool_reply(
                ("search_documents", _args(query="refund exceptions")),
                ("search_notes", _args(query="refund", note_type="business_rule")),
            ),
            tool_reply(("find_symbol", _args(name="AppController"))),
            answer_reply(DOCS_ANSWER),
        ]
    )

    result = await answer_with_agent(cfg, chat, graph, "Who gets a refund?", notes=notes, docs=docs)

    assert docs.queries == [("refund window", "mix"), ("refund exceptions", "mix")]
    names = [t["function"]["name"] for t in chat.calls[0]["tools"]]
    assert names == [*(t["function"]["name"] for t in TOOLS), "search_documents", "search_notes"]
    system = chat.calls[0]["messages"][0]["content"]
    assert "search_documents" in system and "[n]" in system
    first_out = chat.calls[1]["messages"][-1]["content"]
    assert first_out.startswith("[1] Refund Policy — 2 Rules > 2.1 Window p.3")
    # A chunk seen again keeps its number; the new one is next.
    second_out = chat.calls[2]["messages"][-2]["content"]
    assert "[1] Refund Policy" in second_out and "[2] Refund Policy — 3 Exceptions" in second_out
    notes_out = chat.calls[2]["messages"][-1]["content"]
    assert notes_out.startswith("- note#1 [business rule, verified by alice")
    assert "(on entity Refund)" in notes_out
    assert [(s.ref, s.origin, s.citation) for s in result.sources] == [
        (1, "document", REFUND_1),
        (2, "document", REFUND_2),
        (3, "code", f"src/app.controller.ts:7-17@{SHA[:12]}"),
        (4, "human", "note#1"),
    ]
    assert result.extra["origins"] == {"document": 2, "human": 1, "code": 1}
    assert result.extra["diagnostics"]["doc_searches"] == 2


async def test_document_search_output_is_clipped(cfg, graph):
    from code_fakes import FakeDocs, doc_result

    from enigram.domain.answer import ContextRelation

    many = [(f"c{i}", f"Doc | Part {i} | p.1-1 | #0000{i}", "x" * 5000) for i in range(12)]
    relations = [ContextRelation(f"A{i}", "B", "k", "y" * 500) for i in range(30)]
    docs = FakeDocs({"q": doc_result("q", *many, relations=relations)})
    tools = _tools(cfg, graph, docs=docs)

    out = await tools.run("search_documents", {"query": "q"})

    assert out.count("\n[") + out.startswith("[") == code_agent.DOC_MAX_CHUNKS
    assert len(out) < 12_000
    assert out.count("graph: ") == code_agent.DOC_MAX_RELATIONS
    assert set(tools.doc_citations) == set(range(1, code_agent.DOC_MAX_CHUNKS + 1))


async def test_document_search_failures_and_misses_come_back_as_text(cfg, graph):
    from code_fakes import FakeDocs

    from enigram.domain.errors import EnigramError

    assert "no document" in await _tools(cfg, graph, docs=FakeDocs()).run(
        "search_documents", {"query": "nothing here"}
    )
    failing = _tools(cfg, graph, docs=FakeDocs(error=EnigramError("RAG query is too short.")))
    assert "too short" in await failing.run("search_documents", {"query": "a"})
    # Without an engine the documents are not a tool.
    assert "unknown tool" in await _tools(cfg, graph).run("search_documents", {"query": "q"})


async def test_search_notes_filters_by_type_and_rejects_an_unknown_one(cfg, graph):
    from code_fakes import FakeAnnotations, FakeDocs

    notes = FakeAnnotations()
    rule = await _entity_note(notes, "Refunds only within 30 days.")
    await _entity_note(notes, "Refunds go through a queue.", note_type="technical", ref="Queue")
    tools = _tools(cfg, graph, notes=notes, docs=FakeDocs())

    both = await tools.run("search_notes", {"query": "refunds"})
    rules = await tools.run("search_notes", {"query": "refunds", "note_type": "business_rule"})

    assert both.count("- note#") == 2
    assert rules.count("- note#") == 1 and f"note#{rule.id} [business rule" in rules
    assert "one of business_rule" in await tools.run(
        "search_notes", {"query": "refunds", "note_type": "rule"}
    )
    assert "no team note" in await tools.run("search_notes", {"query": "zebra"})
    assert set(tools.notes_seen) == {1, 2}


async def test_the_agent_route_answers_without_repos_and_is_not_cached(cfg, tmp_path):
    graph = FakeCodeGraph()  # nothing indexed
    docs = _refund_docs()
    cache = tmp_path / "cache"
    for _ in range(2):
        chat = ScriptedChat(
            [
                tool_reply(("search_documents", _args(query="refund window"))),
                answer_reply("Refunds are allowed within 30 days [1]."),
            ]
        )
        result = await answer_with_agent(cfg, chat, graph, "Who?", docs=docs, cache_dir=cache)
        assert len(chat.calls) == 2  # the model ran: no cached answer
    names = [t["function"]["name"] for t in chat.calls[0]["tools"]]
    assert names == ["search_documents", "search_notes"]
    assert "indexed TypeScript/JavaScript repos" not in chat.calls[0]["messages"][0]["content"]
    assert [(s.ref, s.origin) for s in result.sources] == [(1, "document")]
    assert not cache.exists() or not any(cache.iterdir())


async def test_the_summary_reaches_the_agent_and_the_cache_key_but_not_the_guard(
    cfg, graph, tmp_path
):
    from code_fakes import FakeDecider, noul

    history = [
        {"role": "user", "content": "Who may call /users?"},
        {"role": "assistant", "content": "Only admins."},
    ]
    decider = FakeDecider({"answerable": noul(0.9)}, name="jev")
    chat = ScriptedChat(
        [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(FINAL)]
    )
    cache = tmp_path / "cache"
    summary = "Earlier: the user asked about RefreshTokenService."

    await answer_with_agent(
        cfg, chat, graph, "q", cache_dir=cache, decider=decider, history=history, summary=summary
    )

    assert summary in chat.calls[0]["messages"][1]["content"]
    ((state, _),) = decider.calls
    assert "RefreshTokenService" not in state["evidence"]  # an unchecked model text (D2)
    # Another summary is another answer, not the cached one.
    other = ScriptedChat([answer_reply(FINAL)])
    await answer_with_agent(
        cfg, other, graph, "q", cache_dir=cache, history=history, summary="Earlier: nothing."
    )
    assert len(other.calls) == 1


async def test_citations_that_point_at_nothing_are_removed(cfg, graph):
    sha = SHA[:12]
    answer = (
        f"Only admins may load users src/app.controller.ts:7-17@{sha}. "
        f"The guard lives elsewhere src/gone.guard.ts:1-9@{sha}. "
        f"It is long src/app.controller.ts:90-140@{sha}. "
        "Another commit says so src/app.controller.ts:7-17@deadbeef1234. "
        "The handbook agrees [4]."
    )
    chat = ScriptedChat(
        [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(answer)]
    )

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit())

    assert result.answer == (
        f"Only admins may load users src/app.controller.ts:7-17@{sha} [code]. "
        "The guard lives elsewhere [unsupported]. It is long [unsupported]. "
        "Another commit says so [unsupported]. The handbook agrees [unsupported]."
    )
    assert [s.citation for s in result.sources] == [f"src/app.controller.ts:7-17@{sha}"]
    assert result.extra["origins"] == {"code": 1, "unsupported": 4}
    assert result.extra["citations"] == {
        "invalid": [
            {"citation": "[4]", "reason": "no such source"},
            {"citation": f"src/gone.guard.ts:1-9@{sha}", "reason": "missing file"},
            {"citation": f"src/app.controller.ts:90-140@{sha}", "reason": "line beyond file"},
            {"citation": "src/app.controller.ts:7-17@deadbeef1234", "reason": "wrong sha"},
        ]
    }


LOOK = tool_reply(("find_symbol", '{"name": "AppController"}'))
UNCITED = "Only admins: the controller is guarded by RolesGuard."


async def test_an_answer_without_a_citation_gets_one_turn_to_add_it(cfg, graph, tmp_path):
    chat = ScriptedChat([LOOK, answer_reply(UNCITED), answer_reply(FINAL, tokens=(2000, 50))])

    cache = tmp_path / "cache"
    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit(), cache_dir=cache)

    assert result.answer == FINAL.removesuffix(".") + " [code]."
    assert [s.citation for s in result.sources] == [f"src/app.controller.ts:7-17@{SHA[:12]}"]
    assert result.extra["citation_repair"] == {
        "action": "repaired",
        "answer": UNCITED,
        "invalid": [],
        "tokens_in": 2000,
        "tokens_out": 50,
    }
    assert (result.tokens_in, result.tokens_out) == (1000 + 1500 + 2000, 10 + 40 + 50)
    # The model sees what its tools returned and its own answer, and has no tools.
    asked = chat.calls[2]
    assert asked["tools"] is None
    assert [m["role"] for m in asked["messages"][-3:]] == ["tool", "assistant", "user"]
    assert asked["messages"][-2]["content"] == UNCITED
    assert len(list(cache.glob("*"))) == 1


@pytest.mark.parametrize(
    "citation",
    [
        f"src/app.controller.ts:7-60@{SHA[:12]}",  # real lines, but no tool printed 18-60
        f"src/app.service.ts:1-2@{SHA[:12]}",  # a real file no tool showed
        f"src/gone.ts:1-2@{SHA[:12]}",
    ],
)
async def test_a_repair_that_cites_what_no_tool_showed_keeps_the_first_answer(cfg, graph, citation):
    git = FakeGit({"src/app.controller.ts": "x", "src/app.service.ts": "x"})
    chat = ScriptedChat([LOOK, answer_reply(UNCITED), answer_reply(f"Only admins {citation}.")])

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=git)

    assert result.answer == UNCITED.removesuffix(".") + " [unsupported]."
    assert result.sources == []
    repair = result.extra["citation_repair"]
    assert (repair["action"], repair["reason"]) == ("kept", "no usable citation")
    assert [i["citation"] for i in repair["invalid"]] == [citation]


@pytest.mark.parametrize(
    "again",
    [
        dataclasses.replace(answer_reply(FINAL), finish_reason="length"),  # cut off
        answer_reply(""),
        answer_reply(UNCITED),
        answer_reply(FINAL + " [no-context]"),
    ],
)
async def test_an_unusable_repair_keeps_the_first_answer(cfg, graph, again):
    chat = ScriptedChat([LOOK, answer_reply(UNCITED), again])

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit())

    assert result.found and result.answer == UNCITED.removesuffix(".") + " [unsupported]."
    assert result.extra["citation_repair"]["action"] == "kept"


async def test_a_repair_that_cites_after_the_full_stop_is_tagged_per_sentence(cfg, graph):
    cite = f"src/app.controller.ts:7-17@{SHA[:12]}"
    again = answer_reply(f"Only admins may load users. {cite} The office is closed on Sundays.")
    chat = ScriptedChat([LOOK, answer_reply(UNCITED), again])

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit())

    assert result.answer == (
        f"Only admins may load users {cite} [code]. The office is closed on Sundays [unsupported]."
    )


async def test_a_repair_over_the_token_cap_stops_the_query(cfg, graph):
    class OverCap(ScriptedChat):
        async def chat(self, messages, **kw):
            if not self.replies:
                raise BudgetExceeded("query spent 9 tokens, over the cap of 1")
            return await super().chat(messages, **kw)

    with pytest.raises(BudgetExceeded):
        await answer_with_agent(cfg, OverCap([LOOK, answer_reply(UNCITED)]), graph, "q")


async def test_a_huge_range_in_a_file_costs_the_repair_no_memory(cfg, graph):
    text = f"// src/app.controller.ts:1-30000000@{SHA[:12]}"
    read = tool_reply(("read_file", _args(repo="org-app", path="src/app.controller.ts")))
    chat = ScriptedChat([LOOK, read, answer_reply(UNCITED), answer_reply(FINAL)])

    tracemalloc.start()
    try:
        result = await answer_with_agent(
            cfg, chat, graph, "q", open_git=FakeGit({"src/app.controller.ts": text})
        )
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert text in chat.calls[2]["messages"][-1]["content"]
    assert result.extra["citation_repair"]["action"] == "repaired"
    assert peak < 20_000_000


def test_lines_are_shown_when_the_printed_ranges_cover_them_together():
    spans = [(40, 60), (1, 20), (21, 30)]

    assert code_agent._covered(spans, 5, 30) and code_agent._covered(spans, 60, 60)
    assert not code_agent._covered(spans, 25, 45)  # 31-39 were never printed
    assert not code_agent._covered(spans, 50, 61) and not code_agent._covered(spans, 9, 5)
    assert not code_agent._covered([], 1, 1)


async def test_a_failed_repair_keeps_the_answer_and_is_not_cached(cfg, graph, tmp_path):
    class Failing(ScriptedChat):
        async def chat(self, messages, **kw):
            if not self.replies:
                raise EnigramError("provider down")
            return await super().chat(messages, **kw)

    chat = Failing([LOOK, answer_reply(UNCITED)])

    cache = tmp_path / "cache"
    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit(), cache_dir=cache)

    assert result.answer == UNCITED.removesuffix(".") + " [unsupported]."
    assert result.extra["citation_repair"] == {"action": "kept", "error": "provider down"}
    assert list(cache.glob("*")) == []


@pytest.mark.parametrize(
    "replies",
    [
        [answer_reply("Hello, what would you like to know?")],  # no tool ran
        [tool_reply(("find_symbol", '{"name": "Nothing"}')), answer_reply("There is none.")],
        [LOOK, answer_reply("The repos do not say. [no-context]")],
        [LOOK, answer_reply(FINAL)],
    ],
)
async def test_no_repair_without_something_to_cite_or_with_a_citation(cfg, graph, replies):
    chat = ScriptedChat(replies)

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit())

    assert chat.replies == [] and "citation_repair" not in result.extra
    assert result.extra["timings"]["repair"] is None


async def test_code_citations_stay_when_the_store_cannot_be_read(cfg, graph):
    shutil.rmtree(store_path(cfg, URL, None))
    chat = ScriptedChat([answer_reply(FINAL)])

    result = await answer_with_agent(cfg, chat, graph, "q", open_git=FakeGit())

    assert result.extra["origins"] == {"code": 1}
    assert result.extra["citations"] == {"invalid": []}


def test_citation_check_stops_after_the_file_limit(cfg, graph, monkeypatch):
    from enigram.domain.code import CodeCitation

    monkeypatch.setattr(code_agent, "CITATION_MAX_FILES", 1)
    tools = _tools(cfg, graph, open_git=FakeGit())

    assert tools.citation_problem(CodeCitation("src/gone.ts", 1, 2, SHA[:12])) == "missing file"
    assert tools.citation_problem(CodeCitation("src/gone.ts", 1, 2, SHA[:12])) == "missing file"
    assert tools.citation_problem(CodeCitation("src/other.ts", 1, 2, SHA[:12])) is None


async def test_verification_reads_the_cited_code_with_its_surroundings(cfg, graph, tmp_path):
    from code_fakes import FakeAnnotations, FakeDecider, choice, noul

    notes = FakeAnnotations()
    await _note(cfg, graph, notes)
    verifying = dataclasses.replace(cfg, verify_answers=True)
    answer = FINAL + " The team says only admins may load users note#1."
    git = FakeGit()
    reads = []
    run = git.run
    git.run = lambda name, args: reads.append(args) or run(name, args)
    guard = {"answerable": noul(0.9)}
    decider = FakeDecider(guard, default=choice("supports", supports=0.9), name="jev")
    cache = tmp_path / "cache"

    def ask(c):
        chat = ScriptedChat(
            [tool_reply(("find_symbol", _args(name="AppController"))), answer_reply(answer)]
        )
        return answer_with_agent(
            c, chat, graph, "q", notes=notes, decider=decider, open_git=git, cache_dir=cache
        )

    result = await ask(verifying)

    v = result.extra["verification"]
    assert [(s["citations"], s["verdict"]) for s in v["sentences"]] == [
        ([f"src/app.controller.ts:7-17@{SHA[:12]}"], "verified"),
        (["note#1"], "verified"),
    ]
    assert reads[-1] == {"path": "src/app.controller.ts", "start": 1, "end": 37}  # 7-20, 17+20
    state, _ = decider.calls[-1]
    assert state["contexts"]["0"].startswith("src/app.controller.ts\n1: @Roles('admin')")
    assert state["contexts"]["1"] == "Only the admin team may load users."
    assert "verification" not in (await ask(cfg)).extra  # off: another cache entry
    assert len(list(cache.iterdir())) == 2


def test_source_text_is_none_when_the_file_cannot_be_read(cfg, graph):
    git = FakeGit()
    git.run = lambda name, args: "src/app.controller.ts: larger than 1000000 bytes"
    tools = _tools(cfg, graph, open_git=git)

    assert tools.source_text(f"src/app.controller.ts:7-17@{SHA[:12]}") is None
    assert tools.source_text("[3]") is None and tools.source_text("note#1") is None


def test_a_long_cited_range_is_read_without_surroundings(cfg, graph):
    git = FakeGit()
    reads = []
    git.run = lambda name, args: reads.append(args) or "10: x"
    tools = _tools(cfg, graph, open_git=git)

    assert tools.source_text(f"src/app.controller.ts:30-200@{SHA[:12]}") == (
        "src/app.controller.ts\n10: x"
    )
    assert reads == [{"path": "src/app.controller.ts", "start": 30, "end": 200}]


async def test_find_symbol_lists_who_reads_and_writes_a_table_and_what_code_touches(cfg):
    sql = "prisma/migrations/01_init/migration.sql"
    table = sym("report", kind="table", file=sql, lines=(5, 9), signature="report(id INT)")
    reader = sym("getReports", kind="function", file="src/q.ts", lines=(3, 12))
    writer = sym("saveReport", kind="function", file="src/w.ts", lines=(1, 8))
    edges = [
        CodeEdge(reader.id, table.id, "reads_table", reader.file, 6, True),
        CodeEdge(writer.id, table.id, "writes_table", writer.file, 4, True),
        CodeEdge(reader.id, "audit_log", "reads_table", reader.file, 7, False),
    ]
    graph = FakeCodeGraph()
    await graph.replace_repo(
        URL, None, SHA, [], ParsedGraph([table, reader, writer], edges, [], {})
    )
    store_path(cfg, URL, None).mkdir(parents=True)
    (store_path(cfg, URL, None) / "HEAD").write_text("x")
    tools = _tools(cfg, graph)

    out = await tools.run("find_symbol", {"name": "report"})
    code = await tools.run("find_symbol", {"name": "getReports"})

    sha12 = SHA[:12]
    assert f"written by: saveReport src/w.ts:1-8@{sha12} (SQL at line 4)" in out
    assert f"read by: getReports src/q.ts:3-12@{sha12} (SQL at line 6)" in out
    assert f"reads table: report {sql}:5-9@{sha12} (SQL at line 6)" in code
    assert "reads table: audit_log (not in the repository's SQL files)" in code
    assert (1, "src/w.ts") in tools.graph_lines


async def _glossary(graph):
    from code_fakes import FakeTerms

    from enigram.domain.term import TermLink

    terms = FakeTerms()
    fields = {"description": "Extra fields\nsent with an event.", "synonyms": ("event data",)}
    links = (
        TermLink("symbol", "src/app.controller.ts#AppController", 1, "human"),
        TermLink("document", "events.md", None, "llm_pick"),
    )
    await terms.create({"name": "custom properties", "status": "verified", **fields}, "alice")
    await terms.create(
        {"name": "custom event", "status": "proposed", "links": links, "description": "x"}, "bot"
    )
    await terms.create({"name": "custom rejected", "status": "rejected"}, "bob")
    return terms


async def test_search_terms_lists_meaning_synonyms_and_links_verified_first(cfg, graph):
    from code_fakes import FakeDocs

    tools = _tools(cfg, graph, docs=FakeDocs(), terms=await _glossary(graph))

    out = await tools.run("search_terms", {"query": "custom"})

    first, second = out.split("\n")
    assert first == (
        "- custom properties (verified): Extra fields sent with an event. Also called: event data."
    )
    assert second.startswith("- custom event (proposed, an unchecked draft): x Lives in: ")
    name = tools.names[1]
    assert f"symbol src/app.controller.ts#AppController ({name}); document events.md." in second
    assert "rejected" not in out
    assert "no glossary term" in await tools.run("search_terms", {"query": "zebra"})
    # Without a glossary the tool does not exist.
    assert "unknown tool" in await _tools(cfg, graph, docs=FakeDocs()).run(
        "search_terms", {"query": "custom"}
    )


async def test_the_agent_route_offers_search_terms_only_with_a_glossary(cfg, graph):
    terms = await _glossary(graph)
    script = [
        tool_reply(("search_terms", _args(query="custom properties"))),
        answer_reply("Refunds are allowed within 30 days [1]."),
    ]

    chat = ScriptedChat(list(script))
    await answer_with_agent(cfg, chat, graph, "Who?", docs=_refund_docs(), terms=terms)
    names = [t["function"]["name"] for t in chat.calls[0]["tools"]]
    assert names[-3:] == ["search_documents", "search_notes", "search_terms"]
    assert "search_terms" in chat.calls[0]["messages"][0]["content"]
    assert chat.calls[1]["messages"][-1]["content"].startswith("- custom properties (verified)")

    # The code route never gets it, even when a glossary is passed.
    chat = ScriptedChat([answer_reply("No.")])
    await answer_with_agent(cfg, chat, graph, "Who?", terms=terms)
    assert "search_terms" not in [t["function"]["name"] for t in chat.calls[0]["tools"]]
    assert "search_terms" not in chat.calls[0]["messages"][0]["content"]

    # Without a glossary the agent route is as before.
    chat = ScriptedChat([answer_reply("No.")])
    await answer_with_agent(cfg, chat, graph, "Who?", docs=_refund_docs())
    assert "search_terms" not in [t["function"]["name"] for t in chat.calls[0]["tools"]]
    assert "search_terms" not in chat.calls[0]["messages"][0]["content"]


async def test_cited_code_returns_the_cited_lines_with_their_surroundings(cfg, graph):
    source = "\n".join(f"line: {n}" if n != 9 else "" for n in range(1, 60))
    git = FakeGit(files={"src/app.controller.ts": source})

    code = await cited_code(cfg, graph, f"src/app.controller.ts:7-17@{SHA[:12]}", open_git=git)

    assert (code["repo"], code["file"]) == ("org-app", "src/app.controller.ts")
    assert (code["start"], code["end"], code["sha"]) == (7, 17, SHA[:12])
    assert code["lines"][6] == {"n": 7, "text": "line: 7"}
    assert code["lines"][8] == {"n": 9, "text": ""}
    assert git.opened[0][1] == SHA  # the indexed commit


@pytest.mark.parametrize(
    ("citation", "error", "match"),
    [
        ("src/app.controller.ts", EnigramError, "one path"),
        (f"src/a.ts:1@{SHA[:12]} src/b.ts:2@{SHA[:12]}", EnigramError, "one path"),
        ("src/app.controller.ts:7-17@0000000000ff", NotFound, "indexed again"),
        (f"src/gone.ts:1-2@{SHA[:12]}", NotFound, "cannot be read"),
    ],
)
async def test_cited_code_says_why_there_is_none(cfg, graph, citation, error, match):
    with pytest.raises(error, match=match):
        await cited_code(cfg, graph, citation, open_git=FakeGit())
