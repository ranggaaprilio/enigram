import json

from code_fakes import FakeChat, ScriptedChat, sym

from enigram.application.pii_llm import PII_CHECKED, mark_pii_llm, parse_verdicts

SQL = "prisma/migrations/01_init/migration.sql"
USER = sym("user", kind="table", file=SQL, lines=(5, 10), body="CREATE TABLE user (...)")


def col(name, sig, decorators=()):
    return sym(
        f"user.{name}",
        kind="column",
        file=SQL,
        parent=USER.id,
        signature=f"user({name} {sig})",
        decorators=decorators,
    )


PASSWORD = col("password", "VARCHAR(60)", ("pii:credential",))
USERNAME = col("username", "VARCHAR(255)")
DISPLAY = col("display_name", "VARCHAR(255)")
ROLE = col("role", "VARCHAR(50)")


def reply(*entries):
    keys = ("name", "status", "confidence")
    return json.dumps({"columns": [dict(zip(keys, e, strict=True)) for e in entries]})


async def test_the_model_marks_only_open_columns_over_the_threshold():
    chat = FakeChat(
        reply(
            ("password", "not_pii", 0.99),  # the rule's mark stands
            ("username", "pii", 0.95),
            ("display_name", "pii", 0.7),  # under 0.8
            ("role", "review", 0.5),  # review is not a mark
        )
    )

    symbols, report = await mark_pii_llm(chat, [USER, PASSWORD, USERNAME, DISPLAY, ROLE], {})

    by = {s.qualified_name: s for s in symbols}
    assert by["user.username"].decorators == by["user.username"].decorators_text == ("pii:other",)
    assert by["user.password"].decorators == ("pii:credential",)
    assert by["user.display_name"].decorators == by["user.role"].decorators == ()
    assert by["user"].decorators == (PII_CHECKED,)
    [prompt] = chat.prompts
    assert "Table: user" in prompt and "- username VARCHAR(255)" in prompt
    assert chat.kwargs[0]["temperature"] == 0.0
    assert report == {
        "tables": 1,
        "cached": 0,
        "failed": 0,
        "marked": 1,
        "tokens_in": 100,
        "tokens_out": 20,
    }


async def test_an_unchanged_judged_table_reuses_the_previous_marks_without_a_call():
    chat = ScriptedChat([])  # any call fails the test
    old_user = sym("user", kind="table", file=SQL, lines=(5, 10), decorators=(PII_CHECKED,))
    previous = {old_user.id: old_user, USERNAME.id: col("username", "VARCHAR(255)", ("pii:x",))}

    symbols, report = await mark_pii_llm(chat, [USER, USERNAME, ROLE], previous)

    by = {s.qualified_name: s for s in symbols}
    assert by["user.username"].decorators == ("pii:x",)
    assert by["user"].decorators == (PII_CHECKED,)
    assert (report["cached"], report["tables"]) == (1, 0)


async def test_a_failed_reply_keeps_the_rule_marks_and_leaves_the_table_unchecked():
    symbols, report = await mark_pii_llm(FakeChat("not json"), [USER, PASSWORD, ROLE], {})

    assert [s.decorators for s in symbols] == [(), ("pii:credential",), ()]
    assert (report["failed"], report["tables"]) == (1, 0)


async def test_a_table_the_rules_decide_needs_no_call():
    chat = ScriptedChat([])

    symbols, report = await mark_pii_llm(chat, [USER, PASSWORD], {})

    assert symbols[0].decorators == (PII_CHECKED,)
    assert report["tables"] == 0


def test_parse_verdicts_reads_categories_and_skips_bad_entries():
    text = json.dumps(
        {
            "columns": [
                {"name": "email", "status": "pii", "category": "email", "confidence": 0.9},
                {"name": "x", "status": "pii", "confidence": None},
                "junk",
            ]
        }
    )

    assert parse_verdicts(text) == {"email": "pii:email"}
