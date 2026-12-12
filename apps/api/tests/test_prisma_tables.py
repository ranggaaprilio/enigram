from code_fakes import sym

from enigram.application.prisma_tables import prisma_edges, prisma_models
from enigram.domain.code import CodeEdge

SCHEMA = """datasource db {
  provider = "postgresql"
}

model User {
  id String @id @map("user_id")
  @@map("user")
}

model SessionLink {
  id String @id
  @@map(name: "session_link")
}

model AuditLog {
  id Int @id
}
"""
PG = "prisma/migrations/01_init/migration.sql"
TABLES = [
    sym("user", kind="table", file=PG),
    sym("session_link", kind="table", file=PG),
    sym("umami.session_link", kind="table", file="db/clickhouse/schema.sql"),
]


def call(src, dst, line=2):
    return CodeEdge(f"src/q.ts#{src}", dst, "calls_external", "src/q.ts", line, False)


def test_models_map_accessors_to_tables(tmp_path):
    (tmp_path / "prisma").mkdir()
    (tmp_path / "prisma" / "schema.prisma").write_text(SCHEMA)
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "schema.prisma").write_text("model Other {\n}\n")

    assert prisma_models(tmp_path) == (
        {"user": "user", "sessionLink": "session_link", "auditLog": "AuditLog"},
        "postgres",
    )


def test_client_calls_become_read_and_write_edges(tmp_path):
    (tmp_path / "schema.prisma").write_text(SCHEMA)
    edges = [
        call("getUser", "prisma.client.user.findUnique"),
        call("getUser", "prisma.client.user.findMany", line=5),  # same edge
        call("claim", "tx.sessionLink.deleteMany", line=7),
        call("audit", "client.auditLog.create"),
        call("chart", "chart.update"),  # not a model
        call("misc", "prisma.client.user.$transaction"),  # not a model operation
        CodeEdge("src/q.ts#x", "src/r.ts#user", "calls", "src/q.ts", 1, True),
    ]

    found, report = prisma_edges(tmp_path, edges, TABLES)

    assert {(e.src.split("#")[1], e.kind, e.dst, e.resolved, e.line) for e in found} == {
        ("getUser", "reads_table", f"{PG}#user", True, 2),
        ("claim", "writes_table", f"{PG}#session_link", True, 7),
        ("audit", "writes_table", "AuditLog", False, 2),
    }
    assert report == {
        "models": 3,
        "calls": 4,
        "reads_table": 1,
        "writes_table": 2,
        "unresolved": 1,
        "unresolved_sample": ["AuditLog"],
    }


def test_no_schema_no_edges(tmp_path):
    assert prisma_edges(tmp_path, [call("a", "prisma.user.findMany")], TABLES) == ([], {})
