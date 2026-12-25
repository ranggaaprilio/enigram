import json

import pytest

from enigram.adapters.driving import cli
from enigram.application.evaluation.compare import compare_answers
from enigram.domain.errors import EnigramError


def cite(file="src/a.ts", start=1, end=5):
    return {"citation": "as written", "ref": None, "file": file, "start": start, "end": end}


def item(qid, *citations, found=True, secs=2.0, tokens=100):
    return {
        "id": qid,
        "found": found,
        "citations": list(citations),
        "query_secs": secs,
        "tokens_in": tokens,
        "tokens_out": 10,
        "error": None,
    }


def run(*items, sha="g1"):
    return {"mode": "enigram-agent", "golden_sha256": sha, "items": list(items)}


def test_counts_questions_whose_citation_set_or_abstention_changed():
    a = run(item("q1", cite(), cite("src/b.ts")), item("q2", cite()), item("q3", secs=9.0))
    b = run(
        item("q1", cite("src/b.ts"), cite(), cite()),  # same set: order and repeats do not count
        item("q2", cite(end=6), secs=4.0),
        item("q3", found=False, secs=3.0, tokens=400),
    )

    got = compare_answers(a, b)

    assert got["questions"] == 3
    assert got["citations_changed"] == ["q2"]
    assert got["abstain_changed"] == ["q3"]
    assert (got["p50_secs_a"], got["p50_secs_b"]) == (2.0, 3.0)
    assert (got["tokens_a"], got["tokens_b"]) == (330, 630)
    assert got["failed"] == []


def test_a_failed_question_is_listed_and_not_compared():
    a = run(item("q1", cite()), {"id": "q2", "error": "provider down"})
    b = run(item("q1", cite()), item("q2", cite()))

    got = compare_answers(a, b)

    assert (got["questions"], got["failed"], got["citations_changed"]) == (1, ["q2"], [])


@pytest.mark.parametrize("b", [run(item("q1"), sha="g2"), run(item("q2"))])
def test_refuses_runs_of_different_questions(b):
    with pytest.raises(EnigramError, match="same questions"):
        compare_answers(run(item("q1")), b)


def test_cli_prints_the_difference(cfg, tmp_path, capsys, monkeypatch):
    paths = []
    for name, answers in (("a", run(item("q1", cite()))), ("b", run(item("q1")))):
        path = tmp_path / f"answers-{name}.json"
        path.write_text(json.dumps(answers), encoding="utf-8")
        paths.append(str(path))
    monkeypatch.setattr(cli.Config, "from_env", classmethod(lambda cls: cfg))

    assert cli.main(["golden", "compare", *paths]) == 0
    assert "citations changed 1/1: q1" in capsys.readouterr().out
