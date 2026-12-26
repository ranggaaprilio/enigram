"""One digest for the content of a code graph, to show that a graph did not change: row counts
can stay the same while an edge points at another symbol. It covers what the parser found, not
database ids, times, summaries, embeddings, or text that redaction and column marks rewrite
(`body_hash` stands for the declaration)."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass

from enigram.application.ports import ParsedGraph

# Bump when the rows or their encoding change: digests of two versions cannot be compared.
VERSION = "eg-graph-v1"


@dataclass(frozen=True)
class Digest:
    count: int
    digest: str  # SHA-256, hex


@dataclass(frozen=True)
class GraphFingerprint:
    version: str
    symbols: Digest
    edges: Digest
    entrypoints: Digest
    digest: str  # over the version and the three above


def _digest(rows: Iterable[tuple]) -> Digest:
    # JSON escapes every separator, so two different rows never give the same line. Sorted here,
    # not in SQL, where the order depends on the database's collation.
    lines = sorted(json.dumps(row) for row in rows)
    return Digest(len(lines), hashlib.sha256("\n".join(lines).encode()).hexdigest())


def graph_fingerprint(graph: ParsedGraph) -> GraphFingerprint:
    symbols = _digest(
        (s.id, s.kind, s.file, s.line_start, s.line_end, s.body_hash) for s in graph.symbols
    )
    edges = _digest((e.src, e.dst, e.kind, e.line, e.resolved) for e in graph.edges)
    # A set, as they are stored: code_entrypoints keeps one row per symbol, kind and route.
    entrypoints = _digest({(e.symbol, e.kind, e.route) for e in graph.entrypoints})
    parts = [[d.count, d.digest] for d in (symbols, edges, entrypoints)]
    whole = hashlib.sha256(json.dumps([VERSION, *parts]).encode()).hexdigest()
    return GraphFingerprint(VERSION, symbols, edges, entrypoints, whole)
