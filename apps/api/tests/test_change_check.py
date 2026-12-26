import pytest
from code_fakes import FakeAnnotations, FakeCodeGraph, FakeDecider, noul, sym

from enigram.application.change_check import (
    DRIFTED,
    MAX_NOTES,
    NO_SYMBOL,
    REMOVED,
    Skipped,
    apply_hunks,
    check_change,
    parse_diff,
)
from enigram.application.ports import ParsedGraph
from enigram.domain.code import CodeEdge
from enigram.domain.errors import EnigramError

FILE = "src/price.ts"
# src/price.ts as indexed:
#  1 export class Price {
#  2   discount(total, pct) {
#  3     if (pct > 30) throw new Error('too much');
#  4     return total * (1 - pct / 100);
#  5   }
#  6
#  7   tax(total) {
#  8     return total * 0.1;
#  9   }
# 10 }
DISCOUNT = sym(
    "Price.discount",
    file=FILE,
    lines=(2, 5),
    body="discount(total, pct) {\n"
    "    if (pct > 30) throw new Error('too much');\n"
    "    return total * (1 - pct / 100);\n"
    "  }",
)
TAX = sym("Price.tax", file=FILE, lines=(7, 9), body="tax(total) {\n    return total * 0.1;\n  }")

DROP_CHECK = """\
diff --git a/src/price.ts b/src/price.ts
index 1111111..2222222 100644
--- a/src/price.ts
+++ b/src/price.ts
@@ -1,6 +1,5 @@
 export class Price {
   discount(total, pct) {
-    if (pct > 30) throw new Error('too much');
     return total * (1 - pct / 100);
   }

"""


def _diff(header: str, *lines: str, file: str = FILE) -> str:
    return "\n".join([f"--- a/{file}", f"+++ b/{file}", header, *lines]) + "\n"


def test_parse_diff_reads_hunks_and_skips_new_files():
    new_file = "--- /dev/null\n+++ b/src/new.ts\n@@ -0,0 +1,2 @@\n+export const a = 1;\n+\n"

    hunks = parse_diff(DROP_CHECK + new_file)

    assert [(h.file, h.old_start, len(h.lines)) for h in hunks] == [(FILE, 1, 6)]
    assert hunks[0].lines[2] == "-    if (pct > 30) throw new Error('too much');"
    assert hunks[0].lines[5] == " "  # the blank context line lost its space


def test_parse_diff_counts_hunk_lines_and_rejects_other_text():
    sql = _diff("@@ -3 +3 @@", "--- old comment", "+++ new comment", file="q.sql")

    assert parse_diff(sql)[0].lines == ("--- old comment", "+++ new comment")
    with pytest.raises(EnigramError, match="No hunks"):
        parse_diff("just some text")
    with pytest.raises(EnigramError, match="inside a hunk"):
        parse_diff(_diff("@@ -2,2 +2,2 @@", " ok", "broken"))


def test_apply_hunks_rebuilds_the_body_of_the_touched_symbol_only():
    changed, skipped = apply_hunks([DISCOUNT, TAX], parse_diff(DROP_CHECK))

    assert [(c.symbol.id, c.body) for c in changed] == [
        (DISCOUNT.id, "discount(total, pct) {\n    return total * (1 - pct / 100);\n  }")
    ]
    assert skipped == []


def test_apply_hunks_replaces_first_and_last_lines_in_place():
    diff = _diff(
        "@@ -7,3 +7,4 @@",
        "-  tax(total) {",
        "+  tax(total, rate) {",
        "     return total * 0.1;",
        "-  }",
        "+    // done",
        "+  }",
    )

    changed, _ = apply_hunks([DISCOUNT, TAX], parse_diff(diff))

    assert [c.body for c in changed] == [
        "  tax(total, rate) {\n    return total * 0.1;\n    // done\n  }"
    ]


def test_apply_hunks_leaves_lines_added_around_a_symbol_outside_it():
    diff = _diff("@@ -9,2 +9,4 @@", "   }", "+", "+  fee() { return 1; }", " }")

    changed, skipped = apply_hunks([DISCOUNT, TAX], parse_diff(diff))

    assert changed == []
    assert skipped == [Skipped(FILE, 9, None, NO_SYMBOL)]


def test_apply_hunks_marks_a_fully_deleted_symbol_as_removed():
    diff = _diff("@@ -7,3 +6,0 @@", "-  tax(total) {", "-    return total * 0.1;", "-  }")

    changed, _ = apply_hunks([DISCOUNT, TAX], parse_diff(diff))

    assert [(c.symbol.id, c.body) for c in changed] == [(TAX.id, None)]


def test_apply_hunks_skips_a_symbol_whose_lines_differ_from_the_index():
    diff = _diff("@@ -8 +8 @@", "-    return total * 0.2;", "+    return total * 0.3;")

    changed, skipped = apply_hunks([DISCOUNT, TAX], parse_diff(diff))

    assert changed == []
    assert skipped == [Skipped(FILE, 8, "Price.tax", DRIFTED)]


def test_apply_hunks_reports_files_without_indexed_symbols():
    diff = _diff("@@ -1 +1 @@", "-# Title", "+# New title", file="README.md")

    assert apply_hunks([DISCOUNT], parse_diff(diff)) == (
        [],
        [Skipped("README.md", 1, None, NO_SYMBOL)],
    )


async def _world(*notes: tuple[str, str, str]):
    """The price file indexed as repository 1, with (symbol id, status, text) notes."""
    graph = FakeCodeGraph(ParsedGraph([DISCOUNT, TAX], [], [], {}))
    store = FakeAnnotations()
    for target, status, text in notes:
        fields = {"target_kind": "symbol", "target_ref": target, "repo_id": 1, "text": text}
        await store.create({**fields, "author": "ana", "owner": "ana", "status": status}, "ana")
    return graph, store


async def test_check_change_reports_the_verified_note_the_new_body_contradicts():
    graph, notes = await _world(
        (DISCOUNT.id, "verified", "A discount is never above 30%."),
        (DISCOUNT.id, "proposed", "An agent's guess."),
        (TAX.id, "verified", "Tax is 10%."),
    )
    decider = FakeDecider({"conflict": noul(0.95)})

    result = await check_change(decider, graph, notes, 1, DROP_CHECK)

    assert result.symbols == [DISCOUNT.id]
    assert [(v.note_id, v.p, v.reason) for v in result.violations] == [(1, 0.95, "Fake reason.")]
    assert (result.uncertain, result.skipped) == ([], [])
    assert (result.checked, result.not_checked) == (1, 0)
    state, _ = decider.calls[0]
    assert state["note"] == "A discount is never above 30%."
    assert "pct > 30" not in state["code"][DISCOUNT.id]


async def test_check_change_separates_agreeing_and_unclear_verdicts():
    graph, notes = await _world(
        (DISCOUNT.id, "verified", "Returns the discounted total."),
        (DISCOUNT.id, "verified", "Rounds to cents."),
    )

    def verdict(state):  # the change is what makes the second note unclear
        old = "pct > 30" in state["code"][DISCOUNT.id]
        return noul(0.5 if state["note"] == "Rounds to cents." and not old else 0.02)

    decider = FakeDecider({"conflict": verdict})

    result = await check_change(decider, graph, notes, 1, DROP_CHECK)

    assert result.violations == []
    assert [(u.note_id, u.p) for u in result.uncertain] == [(2, 0.5)]
    assert result.checked == 2


@pytest.mark.parametrize(
    ("before", "after", "reported"),
    [(0.43, 0.39, False), (0.40, 0.45, False), (0.95, 0.5, False), (0.40, 0.65, True)],
)
async def test_check_change_only_counts_a_doubt_that_was_there_before(before, after, reported):
    graph, notes = await _world((DISCOUNT.id, "verified", "Valid for 30 seconds."))
    asked = lambda state: noul(before if "pct > 30" in state["code"][DISCOUNT.id] else after)  # noqa: E731

    result = await check_change(FakeDecider({"conflict": asked}), graph, notes, 1, DROP_CHECK)

    assert [u.p for u in result.uncertain] == ([after] if reported else [])
    assert (result.violations, result.checked) == ([], 1)
    assert result.unsure_before == (0 if reported else 1)


async def test_check_change_reports_a_note_when_the_decider_fails():
    graph, notes = await _world((DISCOUNT.id, "verified", "Valid for 30 seconds."))
    decider = FakeDecider(error="down")

    result = await check_change(decider, graph, notes, 1, DROP_CHECK)

    assert [(u.note_id, u.p) for u in result.uncertain] == [(1, None)]
    assert (len(decider.calls), result.unsure_before) == (1, 0)


async def test_check_change_reports_notes_on_a_removed_symbol_without_asking():
    graph, notes = await _world((TAX.id, "verified", "Tax is 10%."))
    decider = FakeDecider()
    diff = _diff("@@ -7,3 +6,0 @@", "-  tax(total) {", "-    return total * 0.1;", "-  }")

    result = await check_change(decider, graph, notes, 1, diff)

    assert [(v.note_id, v.p, v.reason) for v in result.violations] == [(1, None, REMOVED)]
    assert (decider.calls, result.checked) == ([], 0)


async def test_check_change_stops_asking_at_the_cap_and_redacts_the_new_body():
    graph, notes = await _world(*[(TAX.id, "verified", f"Note {i}.") for i in range(MAX_NOTES + 2)])
    decider = FakeDecider({"conflict": noul(0.02)})
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    diff = _diff("@@ -8 +8 @@", "-    return total * 0.1;", f"+    return total * rate('{key}');")

    result = await check_change(decider, graph, notes, 1, diff)

    assert (result.checked, result.not_checked) == (MAX_NOTES, 2)
    assert len(decider.calls) == MAX_NOTES
    assert key not in decider.calls[0][0]["code"][TAX.id]


async def test_check_change_refuses_an_oversized_diff():
    graph, notes = await _world()

    with pytest.raises(EnigramError, match="send it in parts"):
        await check_change(FakeDecider(), graph, notes, 1, "x" * 200_001)


async def test_check_change_warns_about_touched_pii_columns():
    sql = "prisma/migrations/01_init/migration.sql"
    email = sym(
        "user.email",
        kind="column",
        file=sql,
        lines=(3, 3),
        body='    "email" VARCHAR(255),',
        decorators=("pii:email_address",),
    )
    theme = sym("user.theme", kind="column", file=sql, lines=(4, 4), body='    "theme" TEXT')
    graph = FakeCodeGraph(ParsedGraph([email, theme], [], [], {}))
    diff = _diff(
        "@@ -3,2 +3,2 @@",
        '-    "email" VARCHAR(255),',
        '+    "email" VARCHAR(320),',
        '     "theme" TEXT',
        file=sql,
    )

    result = await check_change(FakeDecider({}), graph, FakeAnnotations(), 1, diff)

    assert result.symbols == [email.id]
    assert [(p.symbol, p.category) for p in result.pii] == [(email.id, "email_address")]


async def test_check_change_lists_the_code_that_uses_a_touched_table():
    sql = "prisma/migrations/01_init/migration.sql"
    table = sym(
        "report",
        kind="table",
        file=sql,
        lines=(1, 4),
        body="CREATE TABLE report (\n  id INT,\n  name TEXT\n)",
    )
    # Added by a later migration: only the column's lines are touched, not the table's.
    later = "prisma/migrations/02_name/migration.sql"
    name = sym(
        "report.name",
        kind="column",
        file=later,
        lines=(1, 1),
        body="ALTER TABLE report ADD name TEXT;",
        parent=table.id,
    )
    reader = sym("getReports", kind="function", file="src/q.ts", lines=(1, 5))
    writer = sym("saveReport", kind="function", file="src/w.ts", lines=(1, 5))
    edges = [
        CodeEdge(reader.id, table.id, "reads_table", reader.file, 2, True),
        CodeEdge(writer.id, table.id, "writes_table", writer.file, 3, True),
    ]
    graph = FakeCodeGraph(ParsedGraph([table, name, reader, writer], edges, [], {}))
    diff = _diff(
        "@@ -1,1 +1,1 @@",
        "-ALTER TABLE report ADD name TEXT;",
        "+ALTER TABLE report ADD title TEXT;",
        file=later,
    )

    result = await check_change(FakeDecider({}), graph, FakeAnnotations(), 1, diff)

    assert result.symbols == [name.id]
    assert [(u.table, u.symbol, u.kind) for u in result.table_users] == [
        (table.id, reader.id, "reads_table"),
        (table.id, writer.id, "writes_table"),
    ]
