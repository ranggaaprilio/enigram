"""Two answer files of the same questions side by side: which questions changed their citations or
abstention, and the time and tokens of each run. Two runs of one commit give the difference that
appears without any code change (plans/improve-0-baseline.md, 0.2)."""

from statistics import median
from typing import Any

from enigram.domain.errors import EnigramError


def _cited(item: dict[str, Any]) -> set[tuple[Any, ...]]:
    return {(c["file"], c["start"], c["end"]) for c in item["citations"]}


def compare_answers(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    items_a = {i["id"]: i for i in a["items"]}
    items_b = {i["id"]: i for i in b["items"]}
    if a["golden_sha256"] != b["golden_sha256"] or items_a.keys() != items_b.keys():
        raise EnigramError("the two answer files do not have the same questions")
    failed = [q for q in items_a if items_a[q].get("error") or items_b[q].get("error")]
    pairs = {q: (items_a[q], items_b[q]) for q in items_a if q not in failed}
    if not pairs:
        raise EnigramError("no question was answered in both files")
    out: dict[str, Any] = {
        "questions": len(pairs),
        "failed": failed,
        "citations_changed": [q for q, (x, y) in pairs.items() if _cited(x) != _cited(y)],
        "abstain_changed": [q for q, (x, y) in pairs.items() if x["found"] != y["found"]],
    }
    for name, items in zip("ab", zip(*pairs.values(), strict=True), strict=True):
        out[f"p50_secs_{name}"] = median(i["query_secs"] for i in items)
        out[f"tokens_{name}"] = sum(i["tokens_in"] + i["tokens_out"] for i in items)
    return out
