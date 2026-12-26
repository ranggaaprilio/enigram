"""The fingerprint of a code graph: what changes it and what does not."""

import dataclasses

from code_fakes import fixture_graph

from enigram.application.graph_fingerprint import graph_fingerprint
from enigram.application.ports import ParsedGraph


def _with(graph: ParsedGraph, part: str, index: int, **changes) -> ParsedGraph:
    rows = list(getattr(graph, part))
    rows[index] = dataclasses.replace(rows[index], **changes)
    return dataclasses.replace(graph, **{part: rows})


def _changed(graph: ParsedGraph) -> set[str]:
    """The parts whose digest differs from fixture_graph()'s."""
    old, new = graph_fingerprint(fixture_graph()), graph_fingerprint(graph)
    parts = {p for p in ("symbols", "edges", "entrypoints") if getattr(old, p) != getattr(new, p)}
    assert (old.digest != new.digest) == bool(parts)
    return parts


def test_input_order_text_and_report_do_not_count():
    g = fixture_graph()
    reversed_ = ParsedGraph(g.symbols[::-1], g.edges[::-1], g.entrypoints[::-1], {"other": 1})

    assert _changed(reversed_) == set()
    # Redaction and column marks change these, not the code: body_hash stands for the text.
    assert _changed(_with(g, "symbols", 0, body="[REDACTED]", signature="", decorators=())) == set()


def test_one_moved_edge_changes_the_edges_and_not_their_number():
    g = fixture_graph()
    moved = _with(g, "edges", 0, dst=g.symbols[2].id)

    assert _changed(moved) == {"edges"}
    assert graph_fingerprint(moved).edges.count == graph_fingerprint(g).edges.count == len(g.edges)


def test_every_identifying_field_counts():
    g = fixture_graph()
    for part, changes in (
        ("symbols", {"id": "x"}),
        ("symbols", {"kind": "function"}),
        ("symbols", {"file": "x.ts"}),
        ("symbols", {"line_start": 7}),
        ("symbols", {"line_end": 99}),
        ("symbols", {"body_hash": "x"}),
        ("edges", {"src": "x"}),
        ("edges", {"kind": "injects"}),
        ("edges", {"line": 99}),
        ("edges", {"resolved": False}),
        ("entrypoints", {"symbol": "x"}),
        ("entrypoints", {"kind": "page"}),
        ("entrypoints", {"route": "GET /x"}),
    ):
        assert _changed(_with(g, part, 0, **changes)) == {part}, changes


def test_repeated_edges_count_and_repeated_entry_points_do_not():
    g = fixture_graph()

    # As they are stored: code_edges keeps both rows, code_entrypoints one.
    assert _changed(dataclasses.replace(g, edges=[*g.edges, g.edges[0]])) == {"edges"}
    twice = dataclasses.replace(g, entrypoints=[*g.entrypoints, g.entrypoints[0]])
    assert _changed(twice) == set()


def test_the_values_are_pinned_to_the_version():
    """A failure here means digests noted before can no longer be compared: bump VERSION."""
    found = graph_fingerprint(fixture_graph())

    assert found.version == "eg-graph-v1"
    assert found.digest == "fe40d9fe4f5be2be7e3bd69e16a68f236992b4102b7982c1cdc55926fcb2e056"
