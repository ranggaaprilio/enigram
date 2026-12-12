from datetime import UTC, datetime

from enigram.application.readiness import readiness

AT = datetime(2026, 12, 1, tzinfo=UTC)
FULL = {"summaries": {"flows": 4}, "embeddings": {"texts": 120}}


def _repo(report, ref=None, remote_sha="abc1234", error=None):
    return {
        "url": "https://github.com/org/app",
        "ref": ref,
        "indexed_sha": "abc1234",
        "indexed_at": AT,
        "report": report,
        "remote_sha": remote_sha,
        "remote_checked_at": AT,
        "remote_error": error,
    }


def test_an_empty_workspace_is_blocked():
    result = readiness([], [], decision_layer=True)

    assert result["ready"] is False
    assert len(result["blockers"]) == 1
    assert "Nothing is indexed" in result["blockers"][0]
    assert result["warnings"] == []


def test_a_fully_indexed_repository_is_ready_without_warnings():
    result = readiness([_repo(FULL)], [], decision_layer=True)

    assert result["ready"] is True
    assert result["blockers"] == result["warnings"] == []
    assert result["repos"] == [
        {
            "repo": "https://github.com/org/app",
            "ref": None,
            "indexed_sha": "abc1234",
            "indexed_at": AT.isoformat(),
            "flows": 4,
            "embeddings": 120,
            "remote": "current",
        }
    ]


def test_indexed_documents_alone_are_enough():
    docs = [{"status": "indexed"}, {"status": "failed"}, {"status": "queued"}]

    result = readiness([], docs, decision_layer=True)

    assert result["ready"] is True
    assert result["documents"] == {"indexed": 1, "failed": 1, "queued": 1}
    assert result["warnings"] == [
        "1 document(s) failed to index (see list_documents)",
        "1 document(s) are not indexed yet (see list_documents)",
    ]


def test_a_repository_without_symbols_does_not_count_as_indexed():
    report = {"warning": "No symbols in the code graph"}

    result = readiness([_repo(report, ref="main")], [], decision_layer=True)

    assert result["ready"] is False
    assert result["warnings"][0].startswith("https://github.com/org/app@main: no symbols")


def test_missing_summaries_and_embeddings_are_warnings():
    # A repository indexed before summaries ran (or whose job failed in them) has neither key.
    result = readiness([_repo({})], [], decision_layer=True)

    assert result["ready"] is True
    assert [w.split(": ", 1)[1].split(",")[0] for w in result["warnings"]] == [
        "no flow summaries",
        "no code embeddings",
    ]
    assert result["repos"][0]["flows"] is None


def test_a_remote_ahead_or_unreachable_is_a_warning():
    behind = readiness([_repo(FULL, remote_sha="def5678")], [], decision_layer=True)
    failed = readiness([_repo(FULL, error="403")], [], decision_layer=True)

    assert behind["repos"][0]["remote"] == "behind"
    assert "newer than the indexed one" in behind["warnings"][0]
    assert failed["repos"][0]["remote"] == "unreachable"
    assert "may be out of date" in failed["warnings"][0]


def test_no_code_graph_and_no_decision_layer_are_warnings():
    result = readiness(None, [{"status": "indexed"}], decision_layer=False)

    assert result["ready"] is True
    assert result["repos"] == []
    assert result["decision_layer"] is False
    assert "needs Postgres" in result["warnings"][0]
    assert "decision layer is off" in result["warnings"][1]
