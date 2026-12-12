"""plans/ontology-features.md, feature 1, phase A0: can phrase coverage tell answerable from
unanswerable golden questions before anything is answered? Each question is split into 1-5
phrases by one model call, each phrase is looked up alone (code: the symbol embeddings; docs:
the chunk vectors), and its best cosine similarity is kept. A question is covered at threshold t
when every phrase reaches t, so its score is the lowest phrase similarity, and the gate is
whether one t puts every answerable question above every unanswerable one. Code set: the
unanswerable questions and the dev split of `behavior` (behavior_annotation answers come from a
note, which A0 does not search). Document set: unanswerable against all the others."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from enigram.application.evaluation.golden import UNANSWERABLE, GoldenQuestion
from enigram.application.evaluation.golden_run import _pinned_repo, load_golden_checked
from enigram.application.evaluation.route_eval import _git_head
from enigram.application.files import atomic_write_text, file_sha256
from enigram.config import Config
from enigram.domain.errors import EnigramError

MAX_PHRASES = 5

SPLIT_PROMPT = """Split the question into the concepts the sources must contain for it to be \
answerable, so that each concept can be looked up on its own in {source}.

Rules:
- 1 to {max_phrases} short noun phrases, each naming one thing: a feature, component, setting, \
behaviour or entity.
- Keep a multi-word name as one phrase ("refresh token expiry", not "refresh" and "token").
- Leave out numbers, dates, question words and generic words such as "application", "system", \
"code" or "project".
- Use the question's own words.

Reply with JSON only: {{"phrases": ["...", "..."]}}

Question: {question}"""

SOURCES = {
    "code": "the code of one software repository",
    "docs": "a collection of documents",
}


def parse_phrases(reply: str) -> list[str] | None:
    """The phrases of the model's JSON reply, None when it is not usable: a question that
    cannot be split is not scored (one phrase as wide as the question is almost always found)."""
    try:
        data = json.loads(reply.strip().removeprefix("```json").removesuffix("```"))
    except ValueError:
        return None
    phrases = data.get("phrases") if isinstance(data, dict) else None
    if not isinstance(phrases, list):
        return None
    clean = [p.strip() for p in phrases if isinstance(p, str) and p.strip()]
    return clean[:MAX_PHRASES] or None


def separation(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Over the scored rows (score = lowest phrase similarity): whether one threshold puts every
    answerable question above every unanswerable one, the best threshold's accuracy, and the
    AUC (the chance an answerable question scores above an unanswerable one)."""
    scored = [r for r in rows if r["score"] is not None]
    pos = [r["score"] for r in scored if r["answerable"]]
    neg = [r["score"] for r in scored if not r["answerable"]]
    if not pos or not neg:
        return {"answerable": len(pos), "unanswerable": len(neg), "separates": None}
    pairs = [(1.0 if p > n else 0.5 if p == n else 0.0) for p in pos for n in neg]
    best_t, best_correct = 0.0, -1
    for t in sorted({*pos, *neg}):  # covered when score >= t
        correct = sum(p >= t for p in pos) + sum(n < t for n in neg)
        if correct > best_correct:
            best_t, best_correct = t, correct
    return {
        "answerable": len(pos),
        "unanswerable": len(neg),
        "separates": min(pos) > max(neg),
        "lowest_answerable": round(min(pos), 4),
        "highest_unanswerable": round(max(neg), 4),
        "best_threshold": round(best_t, 4),
        "best_accuracy": round(best_correct / len(scored), 3),
        "auc": round(sum(pairs) / len(pairs), 3),
    }


async def score_questions(
    chat: Any, questions: list[GoldenQuestion], kind: str, lookup: Any
) -> list[dict[str, Any]]:
    """Per question: its phrases, each phrase's best match and similarity (`lookup(phrase)`
    returns (id, similarity) or None), and the score; unsplittable questions score None."""
    rows = []
    for q in questions:
        prompt = SPLIT_PROMPT.format(
            source=SOURCES[kind], max_phrases=MAX_PHRASES, question=q.question
        )
        phrases = parse_phrases(await chat.complete(prompt, temperature=0.0, json_mode=True))
        matches = []
        for phrase in phrases or []:
            hit = await lookup(phrase)
            matches.append(
                {
                    "phrase": phrase,
                    "best": hit[0] if hit else None,
                    "similarity": round(hit[1], 4) if hit else 0.0,
                }
            )
        rows.append(
            {
                "id": q.id,
                "category": q.category,
                "answerable": q.category != UNANSWERABLE,
                "question": q.question,
                "phrases": matches,
                "score": min(m["similarity"] for m in matches) if matches else None,
            }
        )
    return rows


def pick(questions: list[GoldenQuestion], code: bool) -> list[GoldenQuestion]:
    if not code:
        return [q for q in questions if q.category != "injection"]
    return [
        q
        for q in questions
        if q.category == UNANSWERABLE or (q.category == "behavior" and q.split == "dev")
    ]


async def run_answerability_eval(
    cfg: Config, deps: Any, golden_paths: list[Path]
) -> dict[str, Any]:
    """Over one golden set, or several of the same repository (as golden-umami.yaml with
    golden-umami-unanswerable.yaml, its comparison group)."""
    sets = [await load_golden_checked(cfg, deps, p) for p in golden_paths]
    golden = sets[0]
    if any(s.repo != golden.repo for s in sets):
        raise EnigramError("the golden files are for different repositories")
    questions = pick([q for s in sets for q in s.questions], code=golden.repo is not None)
    chat = deps.generator()
    head = {
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "golden_file": ", ".join(str(p) for p in golden_paths),
        "golden_sha256": ",".join(file_sha256(p)[:12] for p in golden_paths),
        "workspace": cfg.workspace,
        "llm_model": cfg.llm_model,
    }
    if golden.repo is None:
        async with deps.open_engine() as engine:

            async def lookup_doc(phrase: str) -> tuple[str, float] | None:
                hits = await engine.chunk_similarity(phrase, 1)
                return hits[0] if hits else None

            rows = await score_questions(chat, questions, "docs", lookup_doc)
        kind, embed_model = "docs", cfg.embed_model
    else:
        embedder = deps.code_embedder()
        store = await deps.open_store()
        try:
            graph = await deps.new_code_graph(store)
            repo = await _pinned_repo(graph, golden.repo)

            async def lookup_code(phrase: str) -> tuple[str, float] | None:
                vector = (await embedder.embed([phrase], "query"))[0]
                hits = await graph.search_vectors(repo["id"], vector, embedder.model, 1)
                return hits[0] if hits else None

            rows = await score_questions(chat, questions, "code", lookup_code)
        finally:
            await store.close()
        kind, embed_model = "code", embedder.model
    return {
        **head,
        "kind": kind,
        "embed_model": embed_model,
        "unscored": [r["id"] for r in rows if r["score"] is None],
        "summary": separation(rows),
        "rows": rows,
    }


def answerability_markdown(run: dict[str, Any]) -> str:
    s = run["summary"]
    lines = [
        f"# Answerability A0 {run['created_at']}",
        "",
        f"Golden `{run['golden_file']}` ({run['golden_sha256']}), {run['kind']}, workspace "
        f"{run['workspace']}, split model {run['llm_model']}, embed model {run['embed_model']}, "
        f"git {run.get('git_head') or '-'}.",
        "",
        "Score = the lowest best-match similarity over a question's phrases.",
        "",
        " · ".join(f"{k} {v}" for k, v in s.items()),
        "",
        "| Question | Category | Score | Phrases (similarity) |",
        "|---|---|---|---|",
    ]
    for r in sorted(run["rows"], key=lambda r: (r["score"] is None, -(r["score"] or 0))):
        phrases = "; ".join(f"{m['phrase']} ({m['similarity']:.3f})" for m in r["phrases"])
        score = "-" if r["score"] is None else f"{r['score']:.3f}"
        lines.append(f"| {r['id']} | {r['category']} | {score} | {phrases or 'not split'} |")
    return "\n".join(lines) + "\n"


def write_answerability_report(cfg: Config, run: dict[str, Any]) -> Path:
    """data/reports/answerability-<stamp>.json and .md; returns the markdown path."""
    run = {**run, "git_head": run.get("git_head") or _git_head()}
    base = cfg.reports_dir / f"answerability-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    atomic_write_text(base.with_suffix(".json"), json.dumps(run, ensure_ascii=False, indent=2))
    md = base.with_suffix(".md")
    atomic_write_text(md, answerability_markdown(run))
    return md
