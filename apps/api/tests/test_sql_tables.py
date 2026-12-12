from code_fakes import sym

from enigram.application.sql_tables import sql_text, table_edges, tables_of
from enigram.domain.code import SqlUse

PG = "prisma/migrations/01_init/migration.sql"
CH = "db/clickhouse/schema.sql"
TABLES = [
    sym("website_event", kind="table", file=PG),
    sym("session", kind="table", file=PG),
    sym("report", kind="table", file=PG),
    sym("umami.website_event", kind="table", file=CH),
]


def use(symbol, *parts, holes=None, line=3):
    return SqlUse(
        symbol=f"src/q.ts#{symbol}",
        file="src/q.ts",
        line=line,
        callee="rawQuery",
        parts=tuple(parts),
        holes=tuple(holes or ["x"] * (len(parts) - 1)),
    )


def test_holes_alone_on_a_line_are_dropped_and_others_filled():
    u = use(
        "q",
        "select ",
        " as n\nfrom website_event\n  ",
        "\nwhere website_id = {{websiteId::uuid}}",
    )

    assert sql_text(u) == "select 1 as n\nfrom website_event\nwhere website_id = 'x'"


def test_written_targets_are_told_apart_from_read_tables():
    sql = (
        "with recent as (select session_id from website_event) "
        "insert into report (id) select r.session_id from recent r join session s on true"
    )

    assert tables_of(sql, ("postgres",)) == ("postgres", {"website_event", "session"}, {"report"})
    assert tables_of("update session set x = 1", ("postgres",))[2] == {"session"}
    assert tables_of("delete from report where id = 1", ("postgres",))[1:] == (set(), {"report"})


def test_edges_resolve_by_dialect_and_count_what_did_not_parse():
    uses = [
        use("relationalQuery", "select * from website_event join session on true"),
        use("relationalQuery", "select count(*) from website_event", line=9),  # same edge
        use("clickhouseQuery", "select * from website_event"),
        use("cleanup", "delete from report where report_id = {{id}}"),
        use("other", "select * from audit_log"),
        use("broken", "select from where ((("),
    ]

    edges, report = table_edges(uses, TABLES)

    got = {(e.src.split("#")[1], e.kind, e.dst, e.resolved, e.line) for e in edges}
    assert got == {
        ("relationalQuery", "reads_table", f"{PG}#website_event", True, 3),
        ("relationalQuery", "reads_table", f"{PG}#session", True, 3),
        ("clickhouseQuery", "reads_table", f"{CH}#umami.website_event", True, 3),
        ("cleanup", "writes_table", f"{PG}#report", True, 3),
        ("other", "reads_table", "audit_log", False, 3),
    }
    assert report == {
        "sql": 6,
        "parsed": 5,
        "unparsed": 1,
        "reads_table": 4,
        "writes_table": 1,
        "unresolved": 1,
        "unresolved_sample": ["audit_log"],
    }


def test_a_name_in_two_schemas_without_a_dialect_match_stays_unresolved():
    tables = [
        sym("event", kind="table", file="a/schema.sql"),
        sym("event", kind="table", file="b/x.sql"),
    ]

    [edge], _ = table_edges([use("q", "select * from event")], tables)

    assert (edge.dst, edge.resolved) == ("event", False)
