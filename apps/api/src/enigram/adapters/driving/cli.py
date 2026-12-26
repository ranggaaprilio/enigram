"""Index written documents into a LightRAG knowledge graph."""

import argparse
import asyncio
import dataclasses
import logging
import sys
from pathlib import Path
from typing import Any

from enigram.config import Config
from enigram.domain.errors import EnigramError


def _page_range(value: str) -> tuple[int, int]:
    try:
        start, end = (int(x) for x in value.split("-", 1))
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected A-B, got {value!r}") from e
    if start < 1 or end < start:
        raise argparse.ArgumentTypeError(f"invalid page range {value!r}")
    return start, end


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="enigram", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "check",
        help="verify the chat, embedding and decision endpoints, tool calling and embedding dim",
    )

    index = sub.add_parser("index", help="parse PDF/Markdown files and build the LightRAG graph")
    index.add_argument("folder", type=Path, help="folder containing *.pdf, *.md or *.markdown")
    index.add_argument(
        "--pages",
        type=_page_range,
        help="only PDF pages A-B (Markdown is read whole), for quick trials; "
        "writes to <DATA_DIR>/dev to keep the real index",
    )
    index.add_argument("--only", nargs="+", metavar="STEM", help="only these books (file stems)")

    report = sub.add_parser("report", help="rebuild the index quality report")
    report.add_argument("--review", type=Path, help="scored review checklist to include")

    query = sub.add_parser("query", help="answer a question from the index, with sources")
    query.add_argument("question", help="the question, quoted")
    # Literal copy of query.QUERY_MODES so parsing never imports LightRAG; a test keeps them equal.
    query.add_argument(
        "--mode",
        choices=("mix", "naive"),
        default="mix",
        help="mix = GraphRAG (graph + vector, default); naive = vector-only baseline",
    )
    # Literal copy of routing.SCOPES so parsing imports no application code; a test checks it.
    query.add_argument(
        "--scope",
        choices=("auto", "docs", "code"),
        default="auto",
        help="auto = the router picks the documents, the code or both (default); docs = the "
        "LightRAG index; code = the graph-first agent over the indexed TypeScript/JavaScript "
        "repositories "
        "(--mode applies to the documents part only)",
    )
    query.add_argument("--repo", help="repository URL when more than one is indexed")

    repo = sub.add_parser(
        "repo",
        help="index one repository (Markdown and TypeScript/JavaScript code graph) without the API",
    )
    repo.add_argument("url", help="https URL of a public repository")
    repo.add_argument("--ref", help="branch or tag (default: the default branch)")
    repo.add_argument(
        "--limit",
        type=int,
        help="summarise only the first N entry points (quick trial)",
    )

    repo.add_argument(
        "--snapshot",
        action="store_true",
        help="store only the code graph of --ref next to the indexed repository (no tokens)",
    )
    fingerprint = sub.add_parser(
        "repo-fingerprint", help="print the digest of a repository's stored code graph"
    )
    fingerprint.add_argument("url", help="URL of the indexed repository")
    fingerprint.add_argument("--ref", help="branch or tag it was indexed at")

    notes = sub.add_parser("annotations", help="team notes on symbols, entities and documents")
    nsub = notes.add_subparsers(dest="annotations_command", required=True)
    seed = nsub.add_parser(
        "seed", help="create symbol notes from a YAML file (`annotations:` of {target, text})"
    )
    seed.add_argument("file", type=Path, help="YAML with a top-level `annotations:` list")
    seed.add_argument("--repo", required=True, help="URL of the indexed repository")
    seed.add_argument("--ref", help="branch or tag it was indexed at")
    mine = nsub.add_parser(
        "mine-git",
        help="propose notes from the repository's commit messages (chat model: tokens; "
        "plans/ontology-features.md, feature 5)",
    )
    mine.add_argument("--repo", required=True, help="URL of the indexed repository")
    mine.add_argument("--ref", help="branch or tag it was indexed at")
    mine.add_argument(
        "--limit", type=int, default=100, help="commits to read, newest first (default 100)"
    )
    mine.add_argument("--dry-run", action="store_true", help="print the proposals, create none")

    glossary = sub.add_parser("terms", help="the glossary of business terms")
    gsub = glossary.add_subparsers(dest="terms_command", required=True)
    draft = gsub.add_parser(
        "draft",
        help="propose terms from the repository's flow summaries (chat model: tokens; "
        "plans/ontology-features.md, feature 3)",
    )
    draft.add_argument("--repo", required=True, help="URL of the indexed repository")
    draft.add_argument("--ref", help="branch or tag it was indexed at")
    draft.add_argument(
        "--limit", type=int, default=150, help="flows to read, by route (default 150)"
    )
    draft.add_argument("--dry-run", action="store_true", help="print the drafts, store none")

    conflicts = sub.add_parser("conflicts", help="docs-vs-code contradictions")
    csub = conflicts.add_subparsers(dest="conflicts_command", required=True)
    detect = csub.add_parser(
        "detect",
        help="link the repository's document entities to symbols and store the contradictions "
        "(decision layer: run with Jev, thousands of calls)",
    )
    detect.add_argument("--url", required=True, help="URL of the indexed repository")
    detect.add_argument("--ref", help="branch or tag it was indexed at")
    detect.add_argument(
        "--entity",
        action="append",
        metavar="NAME",
        help="dry run on this entity only (repeat for several); nothing is stored",
    )

    regression = sub.add_parser("regression", help="the regression set from agent proposals")
    rsub = regression.add_subparsers(dest="regression_command", required=True)
    export = rsub.add_parser(
        "export", help="write approved MCP proposals that carry a question as YAML"
    )
    export.add_argument(
        "--out", type=Path, default=Path("eval/regression.yaml"), help="output YAML"
    )

    principals = sub.add_parser(
        "principals", help="API keys and their roles per workspace (plans/rbac.md)"
    )
    psub = principals.add_subparsers(dest="principals_command", required=True)
    psub.add_parser("list", help="every principal with its roles")
    add_key = psub.add_parser("add-key", help="make a key; it is printed once")
    add_key.add_argument("name")
    add_key.add_argument("--workspace", help="its workspace and default (WORKSPACE if not set)")
    add_key.add_argument("--role", default="viewer", help="viewer (default), contributor, ...")
    role = psub.add_parser("role", help="set a role in a workspace, or `none` to remove it")
    role.add_argument("name")
    role.add_argument("workspace")
    role.add_argument("role", help="viewer, contributor, maintainer, admin or none")
    default = psub.add_parser(
        "default", help="the workspace a key uses when a request or MCP connection names none"
    )
    default.add_argument("name")
    default.add_argument("workspace")
    owner = psub.add_parser("owner", help="make a principal owner (admin everywhere)")
    owner.add_argument("name")
    owner.add_argument("--off", action="store_true", help="take the owner flag away")
    revoke = psub.add_parser("revoke", help="the key stops working at once")
    revoke.add_argument("name")

    sub.add_parser("mcp", help="run the MCP server on stdio (for Claude Code)")
    sub.add_parser(
        "repo-key", help="print a new REPO_CREDENTIALS_KEY (encrypts private repository tokens)"
    )

    api = sub.add_parser("api", help="run the HTTP API (upload, query, query traces)")
    api.add_argument("--host", default="127.0.0.1", help="bind address (0.0.0.0 in a container)")
    api.add_argument("--port", type=int, default=8080)

    sub.add_parser("worker", help="index uploaded documents from the job queue")

    golden = sub.add_parser("golden", help="golden set: check questions, answer them, count labels")
    gsub = golden.add_subparsers(dest="golden_command", required=True)
    check = gsub.add_parser(
        "check",
        help="validate the golden set against the index (document set) or the pinned "
        "repository (code set)",
    )
    check.add_argument(
        "--graph",
        action="store_true",
        help="check evidence symbols by qualified name in the indexed code graph (needs "
        "`enigram repo` on the pinned ref)",
    )
    answer = gsub.add_parser("answer", help="answer golden questions and write a label sheet")
    route = gsub.add_parser(
        "route",
        help="router accuracy against expected_route (no answer is generated); tune on dev",
    )
    route.add_argument("--split", choices=("dev", "verdict", "reserve"), help="only this split")
    route.add_argument(
        "--allow-verdict",
        action="store_true",
        help="allow the verdict and reserve splits (run once, after the rules are committed)",
    )
    route.add_argument(
        "--no-choice", action="store_true", help="rules only: never ask the decision layer"
    )
    retrieval = gsub.add_parser(
        "retrieval",
        help="retrieval only, no answer: a code set's search_code recall@k and MRR against the "
        "evidence symbols (with --answers, also whether the agent read or cited them); a "
        "document set's context recall and precision per mode (mix, naive)",
    )
    retrieval.add_argument("--split", choices=("dev", "verdict", "reserve"), help="only this split")
    retrieval.add_argument(
        "--allow-verdict", action="store_true", help="allow the verdict and reserve splits"
    )
    retrieval.add_argument(
        "--answers", type=Path, help="an enigram-agent answers file (data/eval/answers-*.json)"
    )
    answerability = gsub.add_parser(
        "answerability",
        help="no answer: split each question into phrases (one model call), look each up and "
        "report whether one similarity threshold separates answerable from unanswerable "
        "questions (code set: unanswerable + dev behavior; plans/ontology-features.md, A0)",
    )
    answerability.add_argument(
        "--file",
        type=Path,
        action="append",
        help="golden YAML; repeat for sets of the same repository (default: eval/golden.yaml)",
    )
    for p in (check, answer, route, retrieval):
        p.add_argument("--file", type=Path, default=Path("eval/golden.yaml"), help="golden YAML")
    # Literal copy of golden_run.SYSTEMS so parsing never imports LightRAG; a test keeps them equal.
    answer.add_argument(
        "--system",
        choices=(
            "mix",
            "naive",
            "code",
            "agent+repo",
            "enigram-agent",
            "router-auto",
            "agent-auto",
            "router-business",
            "agent-business",
        ),
        default="mix",
        help="mix/naive = the document index; code = the code graph (one prompt, frozen "
        "ablation); agent+repo = a coding agent reading the pinned clone; enigram-agent = the "
        "graph-first agent over the repository store; router-/agent-<auto|business> = a chat "
        "agent on the router or on the agent route",
    )
    answer.add_argument("--split", choices=("dev", "verdict", "reserve"), help="only this split")
    answer.add_argument(
        "--category", action="append", help="only this category (repeat for several)"
    )
    answer.add_argument(
        "--allow-verdict",
        action="store_true",
        help="allow the verdict and reserve splits (locked until Phase 7)",
    )
    answer.add_argument("--limit", type=int, help="only the first N questions (quick trial)")
    citations = gsub.add_parser(
        "citations", help="check every file:line@sha citation of an answers file"
    )
    citations.add_argument("answers", type=Path, help="data/eval/answers-<system>-<ts>.json")
    compare = gsub.add_parser(
        "compare", help="which questions two answer files of the same questions differ on"
    )
    compare.add_argument("a", type=Path, help="data/eval/answers-<system>-<ts>.json")
    compare.add_argument("b", type=Path, help="the other run")
    labels = gsub.add_parser("labels", help="count human claim labels in a label sheet")
    labels.add_argument("sheet", type=Path, help="data/eval/labels-<mode>-<ts>.md")
    blind = gsub.add_parser(
        "blind", help="one blind label sheet from several systems' answers (normalized, shuffled)"
    )
    blind.add_argument(
        "answers",
        type=Path,
        nargs="+",
        metavar="ANSWERS",
        help="data/eval/answers-<mode>-<ts>.json, one per system",
    )
    blind.add_argument("--seed", type=int, help="shuffle seed (default random; kept in the key)")
    unblind = gsub.add_parser("unblind", help="score a labelled blind sheet per system")
    unblind.add_argument("sheet", type=Path, help="data/eval/blind-<ts>.md")

    evaluate = sub.add_parser(
        "eval",
        help="score answer files against blind labels (with --judge: Ragas + LLM claim judge)",
    )
    evaluate.add_argument(
        "--answers",
        type=Path,
        nargs="+",
        required=True,
        metavar="ANSWERS",
        help="data/eval/answers-<system>-<ts>.json, one per system",
    )
    evaluate.add_argument(
        "--blind",
        type=Path,
        nargs="*",
        default=[],
        metavar="SHEET",
        help="labelled blind sheets (data/eval/blind-<ts>.md) with their key files",
    )
    evaluate.add_argument(
        "--labels",
        type=Path,
        nargs="*",
        default=[],
        metavar="SHEET",
        help="human claim label sheets (labels-<system>-<ts>.md) to measure the judge against",
    )
    evaluate.add_argument(
        "--judge", action="store_true", help="also run Ragas and the LLM claim judge (slow)"
    )
    return parser


def _setup_logging(level: str) -> None:
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if level != "DEBUG":
        logging.getLogger("lightrag").setLevel(logging.WARNING)
        logging.getLogger("docling").setLevel(logging.WARNING)
        logging.getLogger("mcp").setLevel(logging.WARNING)  # one INFO line per HTTP request


async def _check(cfg: Config) -> int:
    from enigram.bootstrap import build_deps

    result = await build_deps(cfg).check_llm()
    print(f"✓ {cfg.llm_provider} models served: {', '.join(result.models)}")
    print(f"✓ completion {result.completion_secs:.1f}s (thinking_mode={cfg.thinking_mode})")
    print("✓ JSON mode works" if result.json_mode_ok else "✗ JSON mode failed (see log)")
    print(
        "✓ tool calling works"
        if result.tool_calls_ok
        else "✗ tool calling failed (see log): the agent answers through tool calls"
    )
    print(f"✓ {cfg.embed_provider} {result.embed_model} dim {result.embed_dim}")
    print(f"{'✗' if 'jev unavailable' in result.decision else '✓'} decision {result.decision}")
    for warning in result.warnings:
        print(f"! {warning}")
    return 0 if result.json_mode_ok and result.tool_calls_ok else 1


async def _preflight(cfg: Config) -> None:
    """Open the index once: raises `No index found` before the MCP server starts."""
    from enigram.bootstrap import build_deps

    async with build_deps(cfg).open_engine():
        pass


async def _graph_and_manifest(cfg: Config, deps: Any) -> tuple[Any, dict[str, Any]]:
    """For `enigram report`: the entity graph and the manifest it reports on."""
    from enigram.application.indexing import opened_index_state

    async with opened_index_state(cfg, deps) as state:
        manifest = await state.load_manifest()
    return await deps.load_graph(), manifest


async def _index(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.indexing import opened_index_state, run_index
    from enigram.bootstrap import build_deps

    deps = build_deps(cfg)
    async with opened_index_state(cfg, deps) as state:
        run = await run_index(cfg, deps, state, args.folder, pages=args.pages, only=args.only)
    for book in run.up_to_date:
        print(f"{book}: up to date (skipped)")
    for book, entry in run.books.items():
        error = f" — {entry['error']}" if entry.get("error") else ""
        print(f"{book}: {entry.get('status')}{error}")
    if run.report_path:
        print(f"report: {run.report_path}")
    return 1 if run.any_failed else 0


def _source_line(s, code: bool) -> str:
    if code:
        return f"  [{s.ref}] {s.citation} ({s.title})"
    return f"  [{s.ref}] {s.citation.rsplit(' | #', 1)[0]}"


async def _query(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.code_agent import AGENT_MODE, answer_with_agent, repo_name
    from enigram.application.querying import answer_question
    from enigram.application.routing import answer_routed, resolve_scope
    from enigram.application.verification import verification_line, verification_view
    from enigram.bootstrap import build_deps

    deps = build_deps(cfg)
    decider = deps.decider()
    scope = resolve_scope(args.scope, args.repo)
    store = await deps.open_store()
    try:
        notes = await deps.new_annotations(store)
        # A forced documents question never touches the code graph.
        graph = await deps.new_code_graph(store) if scope != "docs" else None

        async def repo_names():
            repos = await graph.list_repos() if graph else []
            return [repo_name(r, cfg.repo_hosts) for r in repos]

        async def ask_code():
            assert graph is not None  # no repos without a graph, so auto never asks
            return await answer_with_agent(
                cfg,
                deps.generator(),
                graph,
                args.question,
                repo_url=args.repo,
                model=cfg.llm_model,
                notes=notes,
                decider=decider,
                embedder=deps.code_embedder(),
            )

        async def ask_docs():
            async with deps.open_engine() as engine:  # only when the documents answer
                return await answer_question(
                    engine,
                    args.question,
                    args.mode,
                    notes=notes,
                    decider=decider,
                    verify=cfg.verify_answers,
                )

        result = await answer_routed(
            args.question,
            scope=scope,
            repo=args.repo,
            decider=decider,
            repo_names=repo_names,
            ask_code=ask_code,
            ask_docs=ask_docs,
        )
    finally:
        await store.close()
    print(result.answer)
    if line := verification_line(verification_view(result.answer, result.extra, cfg.verify_badges)):
        print(f"\n{line}")
    if result.sources:
        print("\nSources:")
        for s in result.sources:
            code = result.mode == AGENT_MODE or s.origin in ("code", "summary", "human")
            print(_source_line(s, code))
    if result.mode == "auto" or result.mode == AGENT_MODE:
        print(
            f"({result.mode}, {result.query_secs:.1f}s, "
            f"{result.tokens_in} in / {result.tokens_out} out tokens, "
            f"{result.extra.get('tool_calls', 0)} tool calls)"
        )
    else:
        print(f"({result.mode}, {result.query_secs:.1f}s)")
    if route := result.extra.get("route"):
        print(f"route: {route['route']} -> {'+'.join(route['targets'])} ({route['method']})")
    return 0 if result.found else 1


async def _repo(cfg: Config, args: argparse.Namespace) -> int:
    import json
    from datetime import datetime

    from enigram.application.files import atomic_write_text
    from enigram.application.repo_sync import index_repo
    from enigram.bootstrap import build_deps

    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        notes = await deps.new_annotations(store)
        result = await index_repo(
            cfg,
            deps,
            args.url,
            args.ref,
            state=await deps.new_index_state(store),
            graph=graph,
            limit=args.limit,
            notes=notes,
            snapshot=args.snapshot,
        )
    finally:
        await store.close()
    for key, value in result["code"].items():
        if key != "diagnostics_sample":
            print(f"code.{key}: {json.dumps(value, default=str)}")
    print(
        f"markdown: {result['files']} files, {len(result['indexed'])} indexed, "
        f"{len(result['failed'])} failed, {result['unchanged']} unchanged"
    )
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = cfg.reports_dir / f"repo-index-{stamp}.json"
    atomic_write_text(path, json.dumps(result, indent=2, default=str))
    print(f"result: {path}")
    return 1 if result["failed"] else 0


async def _repo_fingerprint(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.graph_fingerprint import graph_fingerprint
    from enigram.bootstrap import build_deps
    from enigram.domain.errors import RepoNotIndexed

    store = await (deps := build_deps(cfg)).open_store()
    try:
        graph = await deps.new_code_graph(store)
        repo = await graph.get_repo(args.url, args.ref, snapshots=True)
        if repo is None:
            name = args.url + (f" at {args.ref}" if args.ref else "")
            raise RepoNotIndexed(f"{name} is not indexed in workspace {cfg.workspace}")
        found = graph_fingerprint(await graph.stored_graph(repo["id"]))
    finally:
        await store.close()
    print(f"commit:      {repo['indexed_sha']}")
    for part in ("symbols", "edges", "entrypoints"):
        digest = getattr(found, part)
        print(f"{part + ':':<12} {digest.digest} ({digest.count})")
    print(f"graph:       {found.version}:{found.digest}")
    return 0


def _seed_items(path: Path) -> list[dict]:
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise EnigramError(f"Cannot read {path}: {e}") from e
    items = data.get("annotations") if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(
        isinstance(i, dict) and i.get("target") and i.get("text") for i in items
    ):
        raise EnigramError(f"{path}: expected `annotations:` as a list of {{target, text}}")
    return items


async def _annotations_seed(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.annotations import seed_annotations
    from enigram.bootstrap import build_deps

    items = _seed_items(args.file)
    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        notes = await deps.new_annotations(store)
        repo = await graph.get_repo(args.repo, args.ref)
        if repo is None:
            where = f" ({args.ref})" if args.ref else ""
            raise EnigramError(f"{args.repo}{where} is not indexed; run `enigram repo` first")
        result = await seed_annotations(cfg, graph, notes, repo, items, actor="cli")
    finally:
        await store.close()
    print(f"created {result['created']}, skipped {result['skipped']} (same target and text)")
    for target in result["unresolved"]:
        print(f"unresolved: {target}")
    return 1 if result["unresolved"] else 0


async def _annotations_mine_git(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.git_notes import mine_git_notes
    from enigram.bootstrap import build_deps

    if args.limit < 1:
        raise EnigramError("--limit must be at least 1")
    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        notes = await deps.new_annotations(store)
        repo = await graph.get_repo(args.repo, args.ref)
        if repo is None:
            where = f" ({args.ref})" if args.ref else ""
            raise EnigramError(f"{args.repo}{where} is not indexed; run `enigram repo` first")
        report = await mine_git_notes(
            cfg, deps.generator(), graph, notes, repo, limit=args.limit, dry_run=args.dry_run
        )
    finally:
        await store.close()
    for note in report["notes"]:
        print(f"--- {note['target']} ({note['commit']})\n{note['text']}\n")
    done = "would propose" if args.dry_run else "proposed"
    print(
        f"{report['commits']} commits, {report['read']} read, {report['no_targets']} without "
        f"indexed symbols; {done} {len(report['notes'])} ({report['absent']} not confirmed by the "
        f"check), {report['skipped']} already proposed; {report['calls']} calls, "
        f"{report['tokens_in']} in / {report['tokens_out']} out tokens"
    )
    return 0


async def _terms_draft(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.term_drafts import draft_terms
    from enigram.bootstrap import build_deps

    if args.limit < 1:
        raise EnigramError("--limit must be at least 1")
    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        terms = await deps.new_terms(store)
        repo = await graph.get_repo(args.repo, args.ref)
        if repo is None:
            where = f" ({args.ref})" if args.ref else ""
            raise EnigramError(f"{args.repo}{where} is not indexed; run `enigram repo` first")
        report = await draft_terms(
            deps.generator(), graph, terms, repo, limit=args.limit, dry_run=args.dry_run
        )
    finally:
        await store.close()
    for t in report["terms"]:
        synonyms = f" (also: {', '.join(t['synonyms'])})" if t["synonyms"] else ""
        mark = " [fallback name]" if t["generation_status"] == "fallback" else ""
        print(f"--- {t['name']}{synonyms}{mark}\n{t['description']}")
        print("".join(f"  - {ref}\n" for ref in t["links"]))
    done = "would propose" if args.dry_run else "proposed"
    print(
        f"{report['flows']} flows in {report['batches']} batches ({report['failed']} failed); "
        f"{done} {len(report['terms'])}, {report['existing']} already in the glossary; "
        f"{report['tokens_in']} in / {report['tokens_out']} out tokens"
    )
    return 1 if report["failed"] else 0


async def _conflicts_detect(cfg: Config, args: argparse.Namespace) -> int:
    import json
    from datetime import datetime

    from enigram.application.doc_conflicts import detect_doc_conflicts
    from enigram.application.files import atomic_write_text
    from enigram.bootstrap import build_deps

    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        conflicts = await deps.new_conflicts(store)
        repo = await graph.get_repo(args.url, args.ref)
        if repo is None:
            where = f" ({args.ref})" if args.ref else ""
            raise EnigramError(f"{args.url}{where} is not indexed; run `enigram repo` first")
        report = await detect_doc_conflicts(
            cfg,
            graph,
            conflicts,
            deps.decider(),
            deps.code_embedder(),
            repo,
            state=await deps.new_index_state(store),
            only=args.entity,
        )
    finally:
        await store.close()
    for item in report.get("items", []):
        for c in item["candidates"] or [{"symbol": "(no candidate)"}]:
            print(
                f"{item['entity']} -> {c['symbol']}: link p={c.get('link_p')} "
                f"conflict p={c.get('conflict_p')}"
            )
    for name in report.get("missing", []):
        print(f"{name}: no such entity in the repository's documents")
    summary = {k: v for k, v in report.items() if k not in ("items", "missing")}
    print(json.dumps(summary))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = cfg.reports_dir / f"conflicts-{stamp}.json"
    atomic_write_text(path, json.dumps(report, indent=2, default=str))
    print(f"report: {path}")
    return 0


async def _principals(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application import access
    from enigram.application.audit import record
    from enigram.bootstrap import build_deps
    from enigram.domain.audit import CLI

    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        principals = await deps.new_principals(store)
        audit = await deps.new_audit(store)
        known = {w["name"] for w in await store.list_workspaces()}
        command = args.principals_command
        workspace = getattr(args, "workspace", None) or cfg.workspace
        if command in ("add-key", "role", "default") and workspace not in known:
            raise EnigramError(f"No workspace {workspace!r}")
        if command == "list":
            for p, revoked, roles in await principals.list():
                flags = [f for f, on in (("owner", p.owner), ("revoked", revoked)) if on]
                shown = ", ".join(f"{w}={r}" for w, r in sorted(roles.items())) or "no workspace"
                extra = f" [{', '.join(flags)}]" if flags else ""
                print(f"{p.name} ({p.kind}){extra}: {shown}; default {p.default_workspace}")
        elif command == "add-key":
            key = await access.add_key(principals, args.name, workspace, args.role)
            await record(audit, workspace, CLI, "key.create", args.name, role=args.role)
            print(f"{args.name}: {args.role} in {workspace}. The key, shown only now:")
            print(key)
        elif command == "role":
            role = None if args.role == "none" else args.role
            await access.set_role(principals, args.name, workspace, role)
            action = "member.role" if role else "member.remove"
            await record(audit, workspace, CLI, action, args.name, role=role)
            print(f"{args.name}: {args.role} in {workspace}")
        elif command == "default":
            await access.set_default_workspace(principals, args.name, workspace)
            print(f"{args.name}: default workspace {workspace}")
        elif command == "owner":
            await access.set_owner(principals, args.name, not args.off)
            await record(audit, None, CLI, "owner.set", args.name, owner=not args.off)
            print(f"{args.name}: {'no longer ' if args.off else ''}owner")
        elif command == "revoke":
            await access.revoke(principals, args.name)
            await record(audit, None, CLI, "key.revoke", args.name)
            print(f"{args.name}: revoked")
    finally:
        await store.close()
    return 0


async def _regression_export(cfg: Config, out: Path) -> int:
    import yaml

    from enigram.application.files import atomic_write_text
    from enigram.application.regression import HEADER, regression_doc
    from enigram.bootstrap import build_deps

    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        notes = await deps.new_annotations(store)
        found = await notes.list(via="mcp", limit=10_000)
        repos = {}
        for repo_id in {n.repo_id for n in found if n.repo_id is not None}:
            if repo := await graph.get_repo_by_id(repo_id):
                repos[repo_id] = repo
    finally:
        await store.close()
    doc = regression_doc(found, repos)
    atomic_write_text(out, HEADER + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    print(f"{len(doc['questions'])} questions -> {out}")
    return 0


async def _graph_symbols(cfg: Config, url: str, ref: str | None, pinned_sha: str) -> list:
    """Symbols of the indexed repository at the pinned commit."""
    from enigram.bootstrap import build_deps

    deps = build_deps(cfg)
    store = await deps.open_store()
    try:
        graph = await deps.new_code_graph(store)
        repo = await graph.get_repo(url, ref)
        run = f"`enigram repo {url}" + (f" --ref {ref}`" if ref else "`")
        if repo is None:
            raise EnigramError(f"{url} is not indexed; run {run}")
        if repo["indexed_sha"] != pinned_sha:
            raise EnigramError(
                f"{url} is indexed at {repo['indexed_sha'][:12]}, the golden set pins "
                f"{pinned_sha[:12]}; run {run}"
            )
        return await graph.symbols_in_repo(repo["id"])
    finally:
        await store.close()


def _golden_check(cfg: Config, path: Path, graph: bool = False) -> int:
    from enigram.application.evaluation.golden import (
        BEHAVIOR,
        BEHAVIOR_ANNOTATION,
        DOC_CATEGORIES,
        INJECTION,
        SPLITS,
        TARGET_BEHAVIOR_ANNOTATION,
        TARGET_INJECTION,
        TARGET_PER_CATEGORY,
        TARGET_SPLITS,
        TARGET_UNANSWERABLE,
        TARGET_UNANSWERABLE_CODE,
        UNANSWERABLE,
        check_golden,
        golden_chunks,
        load_golden_set,
    )
    from enigram.application.files import file_sha256
    from enigram.bootstrap import build_deps

    symbols = None
    if graph:
        repo = load_golden_set(path).repo
        if repo is None:
            raise EnigramError("--graph checks a code golden set (one with `repo:`)")
        symbols = asyncio.run(_graph_symbols(cfg, repo.url, repo.ref, repo.pinned_sha))
    chunks = asyncio.run(golden_chunks(cfg, build_deps(cfg), path))
    golden_set, problems = check_golden(cfg, path, symbols=symbols, chunks=chunks)
    questions = golden_set.questions
    width = 14 if golden_set.repo is None else 20
    for q in questions:
        head = f"{q.id:<6} {q.category:<{width}}"
        if golden_set.repo is not None:
            head += f" {q.split or '-':<8}"
        if q.id in problems:
            print(f"{head} ✗")
            for problem in problems[q.id]:
                print(f"         {problem}")
        else:
            print(f"{head} ok  {' '.join(ev.file or ev.chunk_id for ev in q.evidence)}")
    if not questions:
        print(f"{path}: no questions yet")
    if golden_set.repo is not None:
        repo = golden_set.repo
        counts = [
            f"{BEHAVIOR} {s} "
            f"{sum(q.category == BEHAVIOR and q.split == s for q in questions)}/{TARGET_SPLITS[s]}"
            for s in SPLITS
        ]
        for cat, target in (
            (BEHAVIOR_ANNOTATION, TARGET_BEHAVIOR_ANNOTATION),
            (UNANSWERABLE, TARGET_UNANSWERABLE_CODE),
            (INJECTION, TARGET_INJECTION),
        ):
            counts.append(f"{cat} {sum(q.category == cat for q in questions)}/≥{target}")
        print(" · ".join(counts))
        print(f"repo {repo.url} @ {repo.ref} = {repo.pinned_sha[:12]}")
        print(f"golden sha256 {file_sha256(path)}")
        return 1 if problems or not questions else 0
    papers = {ev.book for q in questions for ev in q.evidence if ev.book}
    counts = []
    for cat in DOC_CATEGORIES:
        n = sum(q.category == cat for q in questions)
        note = " (needs ≥2 indexed papers)" if cat == "multi_paper" and len(papers) < 2 else ""
        target = TARGET_UNANSWERABLE if cat == UNANSWERABLE else TARGET_PER_CATEGORY
        counts.append(f"{cat} {n}/{target}{note}")
    print(" · ".join(counts))
    return 1 if problems or not questions else 0


async def _golden_answer(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.evaluation.golden_run import run_golden
    from enigram.bootstrap import build_deps

    run = await run_golden(
        cfg,
        build_deps(cfg),
        args.file,
        args.system,
        args.limit,
        split=args.split,
        categories=tuple(args.category) if args.category else None,
        allow_verdict=args.allow_verdict,
    )
    print(f"answers: {run.answers_path}")
    print(f"labels:  {run.labels_path}")
    if run.failed:
        print(f"{run.failed} question(s) failed; see the answers file")
    return 1 if run.failed else 0


async def _golden_route(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.evaluation.golden import load_golden_set
    from enigram.application.evaluation.route_eval import run_route_eval, write_route_report
    from enigram.application.repo_sync import check_repo_url
    from enigram.application.routing import sources_line
    from enigram.bootstrap import build_deps
    from enigram.domain.budget import metered

    repo = load_golden_set(args.file).repo
    names = [f"{check_repo_url(repo.url, cfg.repo_hosts)}@{repo.ref}"] if repo else []
    decider = None if args.no_choice else build_deps(cfg).decider()
    with metered(None, "golden route") as meter:  # the judge fallback's tokens
        run = await run_route_eval(
            args.file,
            decider=decider,
            sources=sources_line(names),
            split=args.split,
            allow_verdict=args.allow_verdict,
        )
    for category, g in run["by_category"].items():
        accuracy = "-" if g["accuracy"] is None else f"{g['accuracy']:.0%}"
        target = "-" if g["target_accuracy"] is None else f"{g['target_accuracy']:.0%}"
        print(
            f"{category:<20} accuracy {accuracy} ({g['correct']}/{g['decided']} decided, "
            f"{g['labelled']} labelled)  target {target}"
        )
    calls = [d for r in run["rows"] for d in r["decisions"]]
    jev = sum(d.get("tokens_in") or 0 for d in calls)  # Jev reports input tokens in the trace
    print(f"{len(calls)} route choices, {jev} Jev input tokens, {meter.total} judge tokens")
    print(f"report: {write_route_report(cfg, run)}")
    return 0


async def _golden_answerability(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.evaluation.answerability_eval import (
        run_answerability_eval,
        write_answerability_report,
    )
    from enigram.bootstrap import build_deps

    files = args.file or [Path("eval/golden.yaml")]
    run = await run_answerability_eval(cfg, build_deps(cfg), files)
    print(" · ".join(f"{k} {v}" for k, v in run["summary"].items()))
    if run["unscored"]:
        print(f"not split (unscored): {', '.join(run['unscored'])}")
    print(f"report: {write_answerability_report(cfg, run)}")
    return 0


async def _golden_retrieval(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.evaluation.retrieval_eval import (
        run_retrieval_eval,
        write_retrieval_report,
    )
    from enigram.bootstrap import build_deps

    run = await run_retrieval_eval(
        cfg,
        build_deps(cfg),
        args.file,
        split=args.split,
        allow_verdict=args.allow_verdict,
        answers_path=args.answers,
    )
    print(" · ".join(f"{k} {v}" for k, v in run["summary"].items()))
    print(f"report: {write_retrieval_report(cfg, run)}")
    return 0


async def _golden_citations(cfg: Config, path: Path) -> int:
    from enigram.application.evaluation.blind import load_answers
    from enigram.application.evaluation.citations import check_answers, citations_path

    run = load_answers(path)
    repo = run.get("repo")
    symbols = None
    if repo:
        try:
            symbols = await _graph_symbols(cfg, repo["url"], repo["ref"], repo["pinned_sha"])
        except EnigramError as e:
            print(f"note: symbols not checked ({e})")
    result = check_answers(cfg, path, symbols)
    rows = []
    for qid, item in result["items"].items():
        valid = sum(c["valid"] for c in item["citations"])
        rows.append(f"{qid} {valid}/{len(item['citations'])} valid")
        for c in item["citations"]:
            if not c["valid"]:
                print(f"  {qid}: {c['citation']}: {c['reason']}")
    print(" · ".join(rows))
    print(
        f"{result['answers_fully_valid']}/{result['answers']} answers fully valid · "
        f"{result['citations_valid']}/{result['citations']} citations valid · "
        f"{result['sentences_without_citation']} sentences without citation"
    )
    print(f"result: {citations_path(path)}")
    return 0


def _golden_compare(a: Path, b: Path) -> int:
    from enigram.application.evaluation.blind import load_answers
    from enigram.application.evaluation.compare import compare_answers

    got = compare_answers(load_answers(a), load_answers(b))
    for key, label in (("citations_changed", "citations"), ("abstain_changed", "abstention")):
        ids = " ".join(got[key]) or "-"
        print(f"{label} changed {len(got[key])}/{got['questions']}: {ids}")
    print(f"p50 seconds {got['p50_secs_a']:.1f} -> {got['p50_secs_b']:.1f}")
    print(f"tokens {got['tokens_a']:,} -> {got['tokens_b']:,}")
    if got["failed"]:
        print(f"not compared, failed in a run: {' '.join(got['failed'])}")
    return 0


def _golden_labels(sheet: Path) -> int:
    from enigram.application.evaluation.claims import count_claims, label_summary, read_labels

    s = label_summary(read_labels(sheet), count_claims(sheet))
    target = "✓" if s["labelled"] >= 30 else "✗"
    print(
        f"labelled {s['labelled']} (grounded {s['grounded']}, not grounded {s['not_grounded']}), "
        f"skipped {s['skipped']} · target 30-50 {target}"
    )
    return 0


def _golden_blind(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.evaluation.blind import write_blind_sheet

    run = write_blind_sheet(cfg, args.answers, args.seed)
    print(f"sheet: {run.sheet_path}")
    print(f"key:   {run.key_path} (open only after labelling)")
    print(f"{run.questions} questions · {run.systems} systems")
    return 0


def _golden_unblind(sheet: Path) -> int:
    from enigram.application.evaluation.blind import unblind

    for mode, n in unblind(sheet).items():
        judged = n["correct"] + n["wrong"]
        share = f" ({n['correct'] / judged:.0%})" if judged else ""
        print(f"{mode:<12} correct {n['correct']}/{judged}{share} · skipped {n['skipped']}")
    return 0


async def _eval(cfg: Config, args: argparse.Namespace) -> int:
    from enigram.application.evaluation.evaluate import run_eval
    from enigram.bootstrap import build_deps

    run = await run_eval(
        cfg, build_deps(cfg), args.answers, args.blind, args.labels, judge=args.judge
    )
    for criterion, verdict in run.verdicts.items():
        print(f"{criterion}: {verdict}")
    print(f"report: {run.report_path}")
    # A hypothesis that fails is a result, not an error.
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "repo-key":  # needs no configuration
        from enigram.application.repo_auth import new_key

        print(new_key())
        return 0
    try:
        cfg = Config.from_env()
        _setup_logging(cfg.log_level)
        if args.command == "index" and args.pages:
            cfg = dataclasses.replace(
                cfg, data_dir=cfg.data_dir / "dev", workspace=f"{cfg.workspace}_dev"
            )
        if args.command == "check":
            return asyncio.run(_check(cfg))
        if args.command == "index":
            return asyncio.run(_index(cfg, args))
        if args.command == "query":
            return asyncio.run(_query(cfg, args))
        if args.command == "repo":
            return asyncio.run(_repo(cfg, args))
        if args.command == "repo-fingerprint":
            return asyncio.run(_repo_fingerprint(cfg, args))
        if args.command == "annotations" and args.annotations_command == "mine-git":
            return asyncio.run(_annotations_mine_git(cfg, args))
        if args.command == "annotations":
            return asyncio.run(_annotations_seed(cfg, args))
        if args.command == "terms":
            return asyncio.run(_terms_draft(cfg, args))
        if args.command == "conflicts":
            return asyncio.run(_conflicts_detect(cfg, args))
        if args.command == "regression":
            return asyncio.run(_regression_export(cfg, args.out))
        if args.command == "principals":
            return asyncio.run(_principals(cfg, args))
        if args.command == "mcp":
            from enigram.adapters.driving.mcp_server import create_server

            # Fail with a readable error before the host only sees a server that died.
            asyncio.run(_preflight(cfg))
            create_server(cfg).run()  # blocks; runs its own event loop, stdout is the wire
            return 0
        if args.command == "api":
            import uvicorn

            from enigram.adapters.driving.http_api import create_app

            # log_config=None keeps _setup_logging instead of uvicorn's own config. On SIGTERM
            # open connections (a chat's event stream) get the grace period, then the lifespan
            # gives running chat answers the same again (finish_chat_turns).
            uvicorn.run(
                create_app(cfg),
                host=args.host,
                port=args.port,
                log_config=None,
                timeout_graceful_shutdown=cfg.shutdown_grace_secs,
            )
            return 0
        if args.command == "worker":
            from enigram.adapters.driving.worker import run_worker

            try:
                asyncio.run(run_worker(cfg))
            except KeyboardInterrupt:
                pass
            return 0
        if args.command == "golden":
            if args.golden_command == "check":
                return _golden_check(cfg, args.file, args.graph)
            if args.golden_command == "citations":
                return asyncio.run(_golden_citations(cfg, args.answers))
            if args.golden_command == "compare":
                return _golden_compare(args.a, args.b)
            if args.golden_command == "answer":
                return asyncio.run(_golden_answer(cfg, args))
            if args.golden_command == "route":
                return asyncio.run(_golden_route(cfg, args))
            if args.golden_command == "retrieval":
                return asyncio.run(_golden_retrieval(cfg, args))
            if args.golden_command == "answerability":
                return asyncio.run(_golden_answerability(cfg, args))
            if args.golden_command == "blind":
                return _golden_blind(cfg, args)
            if args.golden_command == "unblind":
                return _golden_unblind(args.sheet)
            return _golden_labels(args.sheet)
        if args.command == "eval":
            return asyncio.run(_eval(cfg, args))
        from enigram.application.report import build_report
        from enigram.bootstrap import build_deps

        graph, manifest = asyncio.run(_graph_and_manifest(cfg, build_deps(cfg)))
        print(f"report: {build_report(cfg, graph, manifest, review_file=args.review)}")
        return 0
    except EnigramError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
