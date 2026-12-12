import pytest
from code_fakes import FakeCodeGraph, FakeTerms, sym

from enigram.application.glossary import NewTerm, change_term, create_term, delete_term
from enigram.application.ports import ParsedGraph
from enigram.domain.errors import EnigramError, Forbidden, NotFound
from enigram.domain.term import TermLink, clean_name, written_in

SAVE = sym("saveEventData", kind="function", file="src/queries/event-data.ts")


@pytest.fixture
def graph():
    return FakeCodeGraph(ParsedGraph([SAVE], [], [], {}))


def test_names_that_say_nothing_are_empty():
    assert clean_name("  Custom   property ") == "Custom property"
    assert clean_name("Unknown") == ""
    assert clean_name("x" * 81) == ""


def test_a_synonym_is_written_as_whole_words():
    assert written_in("custom properties", "Stores Custom\nProperties per event.")
    assert not written_in("rate", "generate a report")
    assert not written_in("", "anything")


async def test_a_contributor_proposes_and_a_maintainer_verifies(graph):
    terms = FakeTerms()
    link = {"kind": "symbol", "ref": SAVE.id, "repo_id": 1}
    new = NewTerm(
        "Event data",
        "Custom properties sent with an event.",
        ("custom properties", "Event Data", "custom properties", " event  properties "),
        (link, link, {"kind": "document", "ref": "tracker.md", "repo_id": 9}),
    )

    term = await create_term(graph, terms, new, "qa", "contributor")

    assert term.status == "proposed" and term.verified_by is None
    assert term.synonyms == ("custom properties", "event properties")  # name and repeats dropped
    assert term.links == (
        TermLink("symbol", SAVE.id, 1, "human"),
        TermLink("document", "tracker.md", None, "human"),
    )
    with pytest.raises(Forbidden):
        await change_term(graph, terms, term.id, {"status": "verified"}, "qa", "contributor")

    done = await change_term(graph, terms, term.id, {"status": "verified"}, "lead", "maintainer")

    assert (done.status, done.verified_by) == ("verified", "lead")
    with pytest.raises(Forbidden):  # a verified wording is the maintainer's to change
        await change_term(graph, terms, term.id, {"description": "x"}, "qa", "contributor")
    back = await change_term(graph, terms, term.id, {"status": "rejected"}, "lead", "maintainer")
    assert (back.status, back.verified_at) == ("rejected", None)


async def test_a_maintainers_term_is_verified_unless_proposed(graph):
    terms = FakeTerms()

    verified = await create_term(graph, terms, NewTerm("Website"), "lead", "maintainer")
    proposed = await create_term(graph, terms, NewTerm("Team", proposed=True), "lead", "admin")

    assert (verified.status, verified.verified_by) == ("verified", "lead")
    assert proposed.status == "proposed"


async def test_names_are_unique_in_any_case_and_status(graph):
    terms = FakeTerms()
    first = await create_term(graph, terms, NewTerm("Website"), "lead", "maintainer")
    await change_term(graph, terms, first.id, {"status": "rejected"}, "lead", "maintainer")

    with pytest.raises(EnigramError, match="already exists"):
        await create_term(graph, terms, NewTerm("WEBSITE"), "qa", "contributor")
    other = await create_term(graph, terms, NewTerm("Team"), "qa", "contributor")
    with pytest.raises(EnigramError, match="already exists"):
        await change_term(graph, terms, other.id, {"name": "website"}, "qa", "contributor")
    renamed = await change_term(graph, terms, other.id, {"name": "TEAM"}, "qa", "contributor")
    assert renamed.name == "TEAM"  # its own name in another case


async def test_links_must_name_an_indexed_symbol(graph):
    terms = FakeTerms()

    with pytest.raises(NotFound):
        await create_term(
            graph,
            terms,
            NewTerm("X", links=({"kind": "symbol", "ref": "src/a.ts#gone", "repo_id": 1},)),
            "qa",
            "contributor",
        )
    with pytest.raises(EnigramError, match="repo_id"):
        await create_term(
            graph, terms, NewTerm("X", links=({"kind": "symbol", "ref": SAVE.id},)), "qa", None
        )
    with pytest.raises(EnigramError, match="kind"):
        await create_term(
            graph, terms, NewTerm("X", links=({"kind": "flow", "ref": "a"},)), "q", None
        )


async def test_list_hides_rejected_and_searches_synonyms(graph):
    terms = FakeTerms()
    await create_term(
        graph, terms, NewTerm("Event data", synonyms=("custom properties",)), "q", None
    )
    await create_term(graph, terms, NewTerm("Website"), "lead", "maintainer")
    gone = await create_term(graph, terms, NewTerm("Pixel"), "q", None)
    await change_term(graph, terms, gone.id, {"status": "rejected"}, "lead", "maintainer")

    assert [t.name for t in await terms.list()] == ["Website", "Event data"]  # verified first
    assert [t.name for t in await terms.list(q="CUSTOM")] == ["Event data"]
    assert [t.name for t in await terms.list(status="rejected")] == ["Pixel"]

    await delete_term(terms, gone.id, "lead")
    with pytest.raises(NotFound):
        await delete_term(terms, gone.id, "lead")
