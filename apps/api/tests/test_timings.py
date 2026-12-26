"""extra["timings"]: the wall-clock of an answer and of each stage that called a model."""

import asyncio
import dataclasses

import pytest
from code_fakes import (
    SHA,
    FakeCodeGraph,
    FakeDecider,
    FakeDocs,
    ScriptedChat,
    agent_graph,
    answer_reply,
    doc_result,
    noul,
    tool_reply,
)

from enigram.application.chat import answer_as
from enigram.application.code_agent import answer_with_agent
from enigram.application.querying import answer_question
from enigram.application.routing import answer_routed
from enigram.application.timings import STAGES
from enigram.domain.chat import AGENTS

STEP = 0.02
LOOK = tool_reply(("find_symbol", '{"name": "AppController"}'))
FOUND = answer_reply(f"Yes src/app.controller.ts:7-17@{SHA[:12]}.")


class SlowChat(ScriptedChat):
    async def chat(self, *args, **kw):
        await asyncio.sleep(STEP)
        return await super().chat(*args, **kw)

    async def complete(self, prompt, **kw):
        await asyncio.sleep(STEP)
        return "Who may load users?"


class SlowDocs:
    async def query(self, question, mode, instructions):
        await asyncio.sleep(STEP)
        chunk = ("a-chunk-000", "Refund Policy — 2 Rules p.3", "Refunds within 30 days.")
        found = doc_result(question, chunk)
        return dataclasses.replace(found, answer="Within 30 days [1].")


class SlowDecider(FakeDecider):
    async def decide(self, *args, **kw):
        await asyncio.sleep(STEP)
        return await super().decide(*args, **kw)


def check(timings, ran):
    """The stages in `ran` took time, the others are null, and they fit in the total."""
    assert {s for s in STAGES if timings[s] is not None} == ran
    assert all(timings[s] >= STEP * 0.9 for s in ran)
    assert sum(timings[s] for s in ran) <= timings["total"] + 0.001 * len(ran)


@pytest.fixture
def graph():
    return FakeCodeGraph(agent_graph())


async def test_the_code_agent_times_its_loop_final_turn_and_guard(cfg, graph):
    decider = SlowDecider({"answerable": noul(0.9)})

    result = await answer_with_agent(cfg, SlowChat([LOOK, FOUND]), graph, "q", decider=decider)

    timings = result.extra["timings"]
    check(timings, {"loop", "guard"})
    assert timings["tool_turns"] == 1
    assert STEP * 0.9 <= timings["final_turn"] <= timings["loop"] - STEP * 0.9


async def test_a_citation_repair_is_its_own_stage_not_the_final_turn(cfg, graph):
    replies = [LOOK, answer_reply("Yes."), FOUND]

    result = await answer_with_agent(cfg, SlowChat(replies), graph, "q")

    check(result.extra["timings"], {"loop", "repair"})
    assert result.extra["timings"]["tool_turns"] == 1


async def test_a_guard_that_asked_nothing_is_null(cfg, graph):
    result = await answer_with_agent(cfg, SlowChat([FOUND]), graph, "q")

    check(result.extra["timings"], {"loop"})
    assert result.extra["timings"]["tool_turns"] == 0


async def test_the_documents_route_times_the_engine_and_the_guard(cfg):
    async def repo_names():
        return ["org-app"]

    async def ask_docs():
        return await answer_question(SlowDocs(), "q", decider=decider)

    decider = SlowDecider()
    forced = await answer_routed(
        "q",
        scope="docs",
        repo=None,
        decider=decider,
        repo_names=repo_names,
        ask_code=None,
        ask_docs=ask_docs,
    )

    timings = forced.extra["timings"]
    check(timings, {"documents", "guard"})
    assert timings["final_turn"] is None and timings["tool_turns"] is None


async def test_both_routes_keep_the_timings_of_the_slower_part(cfg, graph):
    async def repo_names():
        return ["org-app"]

    async def ask_code():
        replies = [LOOK, LOOK, FOUND]
        return await answer_with_agent(cfg, SlowChat(replies), graph, "q")

    async def ask_docs():
        return await answer_question(SlowDocs(), "q")

    result = await answer_routed(
        "Tell me something",
        scope="auto",
        repo=None,
        decider=SlowDecider(),  # undecided: both answer
        repo_names=repo_names,
        ask_code=ask_code,
        ask_docs=ask_docs,
    )

    assert result.extra["route"]["targets"] == ("code", "docs")
    check(result.extra["timings"], {"route", "loop"})


async def test_a_chat_follow_up_times_the_rewrite(cfg, graph):
    async def engine():
        return FakeDocs()

    async def on_tool(name, args):
        pass

    async def ask(history):
        return await answer_as(
            AGENTS["auto"],
            "And a normal user?",
            history,
            on_tool,
            cfg=cfg,
            model=SlowChat([LOOK, FOUND]),
            graph=graph,
            notes=None,
            decider=None,
            embedder=None,
            engine=engine,
            repo_names=None,
        )

    history = [{"role": "user", "content": "Who?"}, {"role": "assistant", "content": "Admins."}]
    check((await ask(history)).extra["timings"], {"rewrite", "loop"})
    check((await ask([])).extra["timings"], {"loop"})
