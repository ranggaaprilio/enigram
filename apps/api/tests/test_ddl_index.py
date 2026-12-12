from enigram.application.ddl_index import dialect_of, index_ddl, sequences, statements
from enigram.domain.code import parse_code_citations

INIT = """-- the first migration
CREATE TABLE "team" (
    "team_id" UUID NOT NULL,
    "name" VARCHAR(50) NOT NULL,
    CONSTRAINT "team_pkey" PRIMARY KEY ("team_id")
);

CREATE TABLE "website" (
    "website_id" UUID NOT NULL PRIMARY KEY,
    "name" VARCHAR(100) NOT NULL,
    "user_id" UUID
);

CREATE TABLE "old_log" ("id" INT);
"""

REDESIGN = """ALTER TABLE "website" ADD COLUMN "team_id" UUID;
ALTER TABLE "website" DROP COLUMN "user_id";
ALTER TABLE "website" RENAME COLUMN "name" TO "title";
ALTER TABLE "website" ALTER COLUMN "title" SET DATA TYPE VARCHAR(200);
ALTER TABLE "website" ADD CONSTRAINT "fk" FOREIGN KEY ("team_id") REFERENCES "team"("team_id");
ALTER TABLE "team" RENAME TO "workspace";
DROP TABLE "old_log";
CREATE INDEX "website_team_idx" ON "website"("team_id");
"""


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _by_name(symbols):
    return {s.qualified_name: s for s in symbols}


def test_migrations_apply_in_order(tmp_path):
    _write(
        tmp_path,
        {
            "prisma/migrations/01_init/migration.sql": INIT,
            "prisma/migrations/02_redesign/migration.sql": REDESIGN,
        },
    )

    symbols, edges, report = index_ddl(tmp_path)

    by = _by_name(symbols)
    assert sorted(s.qualified_name for s in symbols if s.kind == "table") == [
        "website",
        "workspace",
    ]
    website = by["website"]
    assert website.id == "prisma/migrations/01_init/migration.sql#website"
    assert (website.line_start, website.line_end) == (8, 12)
    assert website.body.startswith('CREATE TABLE "website"')
    assert website.signature == (
        "website(website_id UUID not null primary key, title VARCHAR(200) not null, team_id UUID"
        " -> team)"
    )
    # A column sits where it was added, under its table.
    team_id = by["website.team_id"]
    assert team_id.kind == "column"
    assert (team_id.file, team_id.line_start) == ("prisma/migrations/02_redesign/migration.sql", 1)
    assert team_id.parent == website.id
    assert "website.user_id" not in by and "website.name" not in by
    assert by["workspace.team_id"].signature == "workspace(team_id UUID not null primary key)"
    assert report == {
        "files": 2,
        "statements": 11,
        "unparsed": 0,
        "unresolved": 0,
        "skipped_migrations": [],
        "uploaded": 0,
        "tables": 2,
        "columns": 5,
        "pii_columns": 0,
    }
    # The foreign key was written before the rename: it names "team", now gone.
    [edge] = edges
    assert (edge.src, edge.kind, edge.dst, edge.resolved) == (
        team_id.id,
        "references",
        "team",
        False,
    )


def test_a_foreign_key_to_a_known_table_resolves(tmp_path):
    _write(
        tmp_path,
        {
            "schema.sql": 'CREATE TABLE "team" ("id" INT PRIMARY KEY);\n'
            'CREATE TABLE "member" ("team_id" INT REFERENCES "team"("id"));\n'
        },
    )

    _, [edge], _ = index_ddl(tmp_path)

    assert (edge.dst, edge.resolved) == ("schema.sql#team", True)


def test_a_schema_file_beside_migrations_wins_and_tests_are_skipped(tmp_path):
    _write(
        tmp_path,
        {
            "db/clickhouse/schema.sql": "CREATE TABLE umami.website_event (website_id UUID) "
            "ENGINE = MergeTree ORDER BY website_id;\n"
            "ALTER TABLE umami.website_event ADD PROJECTION p (SELECT * ORDER BY website_id);\n",
            "db/clickhouse/migrations/01_upgrade.sql": "ALTER TABLE umami.website_event_old "
            "ADD COLUMN x UInt8;\n",
            "tests/docker/init.sql": "CREATE TABLE fixture (id INT);\n",
        },
    )

    symbols, _, report = index_ddl(tmp_path)

    assert [s.qualified_name for s in symbols] == [
        "umami.website_event",
        "umami.website_event.website_id",
    ]
    assert report["skipped_migrations"] == ["db/clickhouse/migrations"]
    assert (report["files"], report["unparsed"], report["unresolved"]) == (1, 1, 0)


def test_rename_table_statements_and_unknown_tables_are_counted(tmp_path):
    _write(
        tmp_path,
        {
            "migrations/01.sql": "CREATE TABLE a (id INT);\nRENAME TABLE a TO b, c TO d;\n"
            "ALTER TABLE missing ADD COLUMN x INT;\n"
        },
    )

    symbols, _, report = index_ddl(tmp_path)

    assert [s.qualified_name for s in symbols if s.kind == "table"] == ["b"]
    assert report["unresolved"] == 2  # c (rename) and missing (alter)


def test_sequences_order_files_and_skip_node_modules(tmp_path):
    _write(
        tmp_path,
        {
            "db/migrations/10_b.sql": "",
            "db/migrations/02_a.sql": "",
            "other/seed.sql": "",
            "node_modules/x/y.sql": "",
        },
    )

    kept, skipped = sequences(tmp_path)

    assert kept == [["db/migrations/02_a.sql", "db/migrations/10_b.sql"], ["other/seed.sql"]]
    assert skipped == []


def test_statements_keep_lines_and_drop_comments():
    text = "-- note\nCREATE TABLE a (\n  id INT\n);\n\n/* x */ DROP TABLE a;"

    [create, drop] = statements(text, "f.sql", "postgres")

    assert (create.start, create.end, create.text) == (2, 4, "CREATE TABLE a (\n  id INT\n)")
    assert (drop.start, drop.text) == (6, "DROP TABLE a")


def test_dialect_comes_from_the_path():
    assert dialect_of("db/clickhouse/schema.sql") == "clickhouse"
    assert dialect_of("db/mysql/01.sql") == "mysql"
    assert dialect_of("prisma/migrations/01/migration.sql") == "postgres"


def test_code_citations_accept_sql_files():
    [citation] = parse_code_citations("see prisma/migrations/01_init/migration.sql:8-12@abc1234")

    assert (citation.file, citation.start, citation.end) == (
        "prisma/migrations/01_init/migration.sql",
        8,
        12,
    )


def test_a_column_sits_on_its_own_line_and_carries_its_pii_mark(tmp_path):
    _write(
        tmp_path,
        {
            "schema.sql": 'CREATE TABLE "user" (\n'
            '    "user_id" UUID NOT NULL,\n'
            '    "email" VARCHAR(255),\n'
            '    "theme" TEXT\n'
            ");\n"
        },
    )

    symbols, _, report = index_ddl(tmp_path)

    by = _by_name(symbols)
    email = by["user.email"]
    assert (email.line_start, email.line_end, email.body) == (3, 3, '    "email" VARCHAR(255),')
    assert email.decorators == email.decorators_text == ("pii:email_address",)
    assert by["user.user_id"].decorators == ("pii:identifier",)
    assert by["user.theme"].decorators == ()
    assert by["user"].body == 'CREATE TABLE "user" (\n' + by["user"].body.split("\n", 1)[1]
    assert report["pii_columns"] == 2


def test_uploaded_schema_merges_into_the_repository_sequence(tmp_path):
    repo, uploads = tmp_path / "repo", tmp_path / "uploads"
    _write(repo, {"prisma/migrations/01_init/migration.sql": INIT})
    _write(
        uploads,
        {
            "b-extra.sql": 'ALTER TABLE "website" ADD COLUMN "domain" TEXT;\n',
            "a-audit.sql": 'CREATE TABLE "team" ("team_id" UUID, "plan" TEXT);\n',
            "clickhouse.sql": "CREATE TABLE umami.website_event (event_id UUID) ENGINE = Log;\n",
        },
    )
    files = {p.name: p for p in uploads.iterdir()}

    symbols, _, report = index_ddl(repo, files)

    by = _by_name(symbols)
    # ALTER extends the repository's table, a CREATE of the same name replaces it (name order).
    assert by["website.domain"].file == "workspace-schema/b-extra.sql"
    assert by["team"].file == "workspace-schema/a-audit.sql"
    assert "team.plan" in by and "team.name" not in by
    # No ClickHouse sequence in the repository: the file is a sequence of its own.
    assert by["umami.website_event"].file == "workspace-schema/clickhouse.sql"
    assert report["uploaded"] == 3 and report["unresolved"] == 0


def test_uploaded_schema_alone_without_repository_sql(tmp_path):
    upload = tmp_path / "schema.sql"
    upload.write_text(INIT)

    symbols, _, report = index_ddl(tmp_path / "empty", {"schema.sql": upload})

    assert {s.qualified_name for s in symbols if s.kind == "table"} == {
        "team",
        "website",
        "old_log",
    }
    assert (report["files"], report["uploaded"]) == (1, 1)
