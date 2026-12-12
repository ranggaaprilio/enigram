from enigram.application.evaluation.answerability_eval import (
    parse_phrases,
    pick,
    score_questions,
    separation,
)
from enigram.application.evaluation.golden import GoldenQuestion


def _q(qid, category, split=""):
    return GoldenQuestion(qid, category, f"question {qid}", "answer", (), split=split)


def _row(score, answerable):
    return {"score": score, "answerable": answerable}


def test_parse_phrases_reads_the_json_and_caps_at_five():
    reply = '```json\n{"phrases": [" login ", "", "a", "b", "c", "d", "e"]}\n```'

    assert parse_phrases(reply) == ["login", "a", "b", "c", "d"]


def test_parse_phrases_refuses_unusable_replies():
    assert parse_phrases("not json") is None
    assert parse_phrases('{"phrases": "login"}') is None
    assert parse_phrases('{"phrases": []}') is None
    assert parse_phrases("[1, 2]") is None


def test_separation_finds_a_clean_threshold():
    rows = [_row(0.4, True), _row(0.3, True), _row(0.2, False), _row(0.1, False)]

    s = separation(rows)

    assert s["separates"] is True
    assert s["best_threshold"] == 0.3
    assert s["best_accuracy"] == 1.0
    assert s["auc"] == 1.0


def test_separation_reports_overlap_and_skips_unscored_rows():
    rows = [_row(0.4, True), _row(0.1, True), _row(0.2, False), _row(None, False)]

    s = separation(rows)

    assert s["separates"] is False
    assert (s["answerable"], s["unanswerable"]) == (2, 1)
    assert s["auc"] == 0.5
    assert s["best_accuracy"] == round(2 / 3, 3)


def test_separation_needs_both_groups():
    assert separation([_row(0.4, True)])["separates"] is None


def test_pick_keeps_unanswerable_and_dev_behavior_for_code():
    questions = [
        _q("b1", "behavior", "dev"),
        _q("b2", "behavior", "verdict"),
        _q("a1", "behavior_annotation", "dev"),
        _q("u1", "unanswerable"),
        _q("i1", "injection"),
    ]

    assert [q.id for q in pick(questions, code=True)] == ["b1", "u1"]
    assert [q.id for q in pick(questions, code=False)] == ["b1", "b2", "a1", "u1"]


class FakeChat:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    async def complete(self, prompt, *, temperature=None, json_mode=False):
        self.prompts.append(prompt)
        return self.replies.pop(0)


async def test_score_questions_takes_the_lowest_phrase_similarity():
    chat = FakeChat(['{"phrases": ["login", "rate limit"]}', "no json"])
    sims = {"login": ("auth#login", 0.4), "rate limit": None}

    async def lookup(phrase):
        return sims[phrase]

    rows = await score_questions(
        chat, [_q("b1", "behavior"), _q("u1", "unanswerable")], "code", lookup
    )

    assert rows[0]["score"] == 0.0  # a phrase with no hit counts as similarity 0
    assert rows[0]["phrases"][0] == {"phrase": "login", "best": "auth#login", "similarity": 0.4}
    assert rows[1]["score"] is None and rows[1]["answerable"] is False
    assert "question b1" in chat.prompts[0]
