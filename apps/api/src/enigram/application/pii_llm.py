"""PII marks for the SQL columns the name rules cannot decide (plans/ontology-features.md,
feature 4, D2b), from one chat-model call per table. The model reads the table name and the
columns' names and types, never a value. A column is marked when the model says `pii` with
confidence ≥ PII_LLM_THRESHOLD; "review" is not marked (auto-ontology marks it, which gave 84
marks with 13 wrong on umami against 51 with 2 at 0.8).

A table whose symbol is unchanged since the previous index (same body_hash, so the same columns
and types) and that was judged then keeps its columns' marks without a call: the table symbol
carries PII_CHECKED once judged. A failed call leaves that table's rule marks, never fails the
index."""

import asyncio
import dataclasses
import json
import logging
from typing import Any

from enigram.application.ports import ChatModel
from enigram.domain.code import CodeSymbol
from enigram.domain.pii import PII_PREFIX
from enigram.domain.pii.models import ColumnInput
from enigram.domain.pii.rules import evaluate_rules

log = logging.getLogger(__name__)

PII_LLM_THRESHOLD = 0.8  # umami: 0.9 caught 5 of 12 clear PII columns, 0.8 caught 9-10
PII_CHECKED = "pii-checked"  # a table symbol's decorator: its columns were judged by the model
MAX_TOKENS = 4000
MAX_PARALLEL = 6

PROMPT = """You decide which columns of one database table hold personal data (PII): values that
identify a natural person directly, or that identify them when combined with other data, and
secrets that let someone act as a person (passwords, keys, one-time codes).
Business, product, configuration and aggregate values are not PII. A surrogate key is PII only
when the table itself describes people. Judge from the names and types only; no values are given.

Table: {table}
Columns (name type):
{columns}

Reply with JSON only: {{"columns": [{{"name": "...", "status": "pii" | "not_pii" | "review",
"category": "snake_case or null", "confidence": 0.0-1.0}}]}}, one entry per column, in order.
Use "review" when the names do not settle it."""


def _undecided(table: CodeSymbol, column: CodeSymbol) -> bool:
    name = column.qualified_name.rsplit(".", 1)[-1]
    own = table.qualified_name.split(".")[-1]
    return evaluate_rules(ColumnInput(column_name=name, table_name=own)) is None


def _type(column: CodeSymbol) -> str:
    """`email VARCHAR(255) not null` from the column signature `user(email VARCHAR(255) ...)`."""
    return column.signature.split("(", 1)[-1].removesuffix(")")


def parse_verdicts(text: str) -> dict[str, str]:
    """Column name → decorator for the columns the reply marks; ValueError on a malformed reply."""
    entries = json.loads(text).get("columns")
    if not isinstance(entries, list):
        raise ValueError("no columns list")
    marks = {}
    for e in entries:
        if not isinstance(e, dict) or e.get("status") != "pii":
            continue
        if float(e.get("confidence") or 0) >= PII_LLM_THRESHOLD and isinstance(e.get("name"), str):
            marks[e["name"]] = f"{PII_PREFIX}{e.get('category') or 'other'}"
    return marks


async def mark_pii_llm(
    chat: ChatModel, symbols: list[CodeSymbol], previous: dict[str, CodeSymbol]
) -> tuple[list[CodeSymbol], dict[str, Any]]:
    """`symbols` with model marks on the undecided columns of each table, and a report.
    `previous` holds the last index's table and column symbols by id."""
    tables = {s.id: s for s in symbols if s.kind == "table"}
    columns: dict[str, list[CodeSymbol]] = {t: [] for t in tables}
    for s in symbols:
        if s.kind == "column" and s.parent in columns:
            columns[s.parent].append(s)
    report = {"tables": 0, "cached": 0, "failed": 0, "marked": 0, "tokens_in": 0, "tokens_out": 0}
    marks: dict[str, str] = {}  # column id → decorator
    checked: set[str] = set()
    sem = asyncio.Semaphore(MAX_PARALLEL)

    async def judge(table: CodeSymbol, cols: list[CodeSymbol]) -> None:
        old = previous.get(table.id)
        if old and old.body_hash == table.body_hash and PII_CHECKED in old.decorators:
            report["cached"] += 1
            checked.add(table.id)
            for c in cols:
                was = previous.get(c.id)
                if was and was.decorators and not c.decorators:
                    marks[c.id] = was.decorators[0]
            return
        if not any(_undecided(table, c) for c in cols):
            checked.add(table.id)  # the rules decided every column: nothing to ask
            return
        prompt = PROMPT.format(
            table=table.qualified_name, columns="\n".join(f"- {_type(c)}" for c in cols)
        )
        try:
            async with sem:
                reply = await chat.chat(
                    [{"role": "user", "content": prompt}],
                    temperature=0.0,
                    max_tokens=MAX_TOKENS,
                    json_mode=True,
                )
            report["tokens_in"] += reply.tokens_in
            report["tokens_out"] += reply.tokens_out
            verdicts = parse_verdicts(reply.text)
        except Exception as e:  # a model or reply failure must not fail the index
            log.warning("[pii] %s: %s", table.qualified_name, e)
            report["failed"] += 1
            return
        report["tables"] += 1
        checked.add(table.id)
        for c in cols:
            mark = verdicts.get(c.qualified_name.rsplit(".", 1)[-1])
            if mark and _undecided(table, c):
                marks[c.id] = mark

    await asyncio.gather(*(judge(tables[t], cols) for t, cols in columns.items()))
    report["marked"] = len(marks)
    out = []
    for s in symbols:
        if s.id in marks:
            s = dataclasses.replace(s, decorators=(marks[s.id],), decorators_text=(marks[s.id],))
        elif s.id in checked:
            s = dataclasses.replace(s, decorators=(*s.decorators, PII_CHECKED))
        out.append(s)
    return out, report
