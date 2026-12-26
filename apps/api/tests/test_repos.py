import dataclasses
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from code_fakes import FakeCodeGraph
from local_blob_store import books_dir
from manifest_files import file_state, load_manifest, save_manifest

from enigram.application import repo_store
from enigram.application import repo_sync as repos
from enigram.application.files import file_sha256
from enigram.application.indexing import IndexRun
from enigram.domain.errors import EnigramError

HOSTS = ("github.com", "gitlab.com")
URL = "https://github.com/org/handbook"


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://github.com/org/handbook", "org-handbook"),
        ("https://github.com/org/handbook.git", "org-handbook"),
        ("https://gitlab.com/group/sub/docs/", "group-sub-docs"),
    ],
)
def test_check_repo_url_names_the_repository(url, name):
    assert repos.check_repo_url(url, HOSTS) == name


@pytest.mark.parametrize(
    ("url", "match"),
    [
        ("http://github.com/org/handbook", "Only https"),
        ("git@github.com:org/handbook.git", "Only https"),
        ("https://user:pw@github.com/org/handbook", "credentials"),
        ("https://github.com:8443/org/handbook", "credentials"),
        ("https://github.com/org/handbook?x=1", "credentials"),
        ("https://github.com/org/handbook#readme", "credentials"),
        ("https://10.0.0.5/org/handbook", "not in REPO_HOSTS"),
        ("https://github.com.evil.io/org/handbook", "not in REPO_HOSTS"),
        ("https://github.com/org/../handbook", "Not a repository path"),
        ("https://github.com/", "Not a repository path"),
    ],
)
def test_check_repo_url_rejects(url, match):
    with pytest.raises(EnigramError, match=match):
        repos.check_repo_url(url, HOSTS)


@pytest.mark.parametrize("ref", ["main", "v1.2", "release/2026", None])
def test_check_ref_accepts_branch_and_tag_names(ref):
    assert repos.check_ref(ref) == ref


@pytest.mark.parametrize("ref", ["-uhack", "--upload-pack=x", "a..b", "has space", "x" * 101])
def test_check_ref_rejects(ref):
    with pytest.raises(EnigramError, match="Not a branch or tag name"):
        repos.check_ref(ref)


def test_repo_book_joins_the_path():
    rel = Path("docs/Getting Started.md")

    assert repos.repo_book("org-handbook", rel) == "org-handbook--docs--Getting-Started"


def _tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_collect_markdown_keeps_only_regular_markdown(tmp_path):
    root = _tree(
        tmp_path / "repo",
        {
            "README.md": "# Readme",
            "docs/guide.MARKDOWN": "# Guide",
            "docs/notes.txt": "not markdown",
            ".git/info.md": "git internals",
            "node_modules/pkg/README.md": "# A package",
            "dist/docs/api.md": "# Built",
            "packages/web/build/notes.md": "# Built too",
            "big.md": "x" * (repos.REPO_MAX_FILE_BYTES + 1),
        },
    )
    secret = _tree(tmp_path / "outside", {"secret.md": "do not index"}) / "secret.md"
    (root / "docs" / "link.md").symlink_to(secret)

    files = repos.collect_markdown(root, "org-handbook")

    assert sorted(files) == ["org-handbook--README", "org-handbook--docs--guide"]


def test_collect_markdown_rejects_name_clashes(tmp_path):
    root = _tree(tmp_path / "repo", {"a b.md": "1", "a-b.md": "2"})

    with pytest.raises(EnigramError, match="both map to document id 'org--a-b'"):
        repos.collect_markdown(root, "org")


def test_collect_markdown_caps_the_file_count(tmp_path, monkeypatch):
    monkeypatch.setattr(repos, "REPO_MAX_FILES", 2)
    root = _tree(tmp_path / "repo", {"a.md": "1", "b.md": "2", "c.md": "3"})

    with pytest.raises(EnigramError, match="More than 2 Markdown files"):
        repos.collect_markdown(root, "org")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_clone_a_real_repository_and_fail_on_a_missing_ref(tmp_path):
    origin = _tree(tmp_path / "origin", {"README.md": "# Readme"})
    git = ["git", "-C", str(origin), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(origin)], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)

    repos.clone(origin.as_uri(), "main", tmp_path / "work" / "clone")

    assert (tmp_path / "work" / "clone" / "README.md").read_text() == "# Readme"
    with pytest.raises(EnigramError, match="git clone failed"):
        repos.clone(origin.as_uri(), "no-such-branch", tmp_path / "work" / "other")


def test_clone_explains_a_credentials_prompt(tmp_path, monkeypatch):
    stderr = "fatal: could not read Username for 'https://github.com': terminal prompts disabled"
    done = subprocess.CompletedProcess([], 128, "", stderr)
    monkeypatch.setattr(repos.subprocess, "run", lambda *a, **kw: done)

    with pytest.raises(EnigramError, match="does not exist or is private"):
        repos.clone(URL, None, tmp_path / "clone")


@pytest.fixture
def fake_sync(cfg, deps, monkeypatch):
    """Repository content to clone, a run_index that marks books indexed, recorded deletions."""

    class FakeSync:
        def __init__(self):
            self.tree: dict[str, str] = {}
            self.indexed: list[list[str]] = []
            self.deleted: list[str] = []
            self.opened = 0
            self.code: list[tuple] = []  # index_code calls: (graph, url, ref, limit, tsconfig seen)
            self.schema: list[dict] = []  # index_code's schema files: name -> text

    fake = FakeSync()

    async def fake_index_code(
        cfg, deps, graph, root, url, ref, *, limit=None, notes=None, decider=None, schema=None, **kw
    ):
        fake.code.append((graph, url, ref, limit, (root / "tsconfig.json").exists()))
        fake.schema.append({n: p.read_text() for n, p in (schema or {}).items()})
        return {"symbols": 3, "summaries": {"flows": 1}, "commit_sha": "a" * 40}

    def fake_clone(url, ref, dest, token=None):
        _tree(dest, fake.tree)

    async def fake_run_index(cfg, deps, state, folder, pages=None, only=None):
        fake.indexed.append(only)
        manifest = load_manifest(cfg)
        run = IndexRun()
        for book in only:
            sha = file_sha256(folder / f"{book}.md")
            entry = manifest["books"].get(book, {})
            if entry.get("sha256") == sha:
                run.up_to_date.append(book)
                continue
            manifest["books"][book] = {"status": "indexed", "sha256": sha}
            run.books[book] = manifest["books"][book]
        save_manifest(cfg, manifest)
        return run

    async def fake_clear():
        return 0

    @asynccontextmanager
    async def fake_open_engine():
        fake.opened += 1
        yield SimpleNamespace(clear_query_cache=fake_clear)

    async def fake_delete(cfg, engine, state, blobs, book):
        fake.deleted.append(book)
        await blobs.delete(f"{book}.md")
        manifest = load_manifest(cfg)
        manifest["books"].pop(book, None)
        save_manifest(cfg, manifest)

    monkeypatch.setattr(repos, "clone", fake_clone)
    monkeypatch.setattr(repos, "run_index", fake_run_index)
    monkeypatch.setattr(repos, "index_code", fake_index_code)
    monkeypatch.setattr(
        repo_store,
        "ensure_store",
        lambda cfg, url, ref, sha, **kw: cfg.repo_store / f"{sha[:4]}.git",
    )
    deps.open_engine = fake_open_engine
    monkeypatch.setattr(repos, "delete_document", fake_delete)
    return fake


async def test_index_repo_indexes_and_tags_every_markdown_file(cfg, deps, fake_sync):
    fake_sync.tree = {"README.md": "# Readme", "docs/guide.md": "# Guide"}

    result = await repos.index_repo(cfg, deps, URL, "main", state=file_state(cfg))

    names = ["org-handbook--README", "org-handbook--docs--guide"]
    assert fake_sync.indexed == [names]
    assert (result["files"], result["indexed"], result["deleted"]) == (2, names, [])
    assert fake_sync.opened == 0  # nothing to delete: no index needed
    entry = load_manifest(cfg)["books"]["org-handbook--docs--guide"]
    assert (entry["repo"], entry["repo_path"], entry["repo_ref"]) == (URL, "docs/guide.md", "main")
    assert (books_dir(cfg) / "org-handbook--README.md").read_text() == "# Readme"


async def test_index_repo_resync_reindexes_changed_and_deletes_removed(cfg, deps, fake_sync):
    fake_sync.tree = {"README.md": "# Readme", "a.md": "# A", "b.md": "# B"}
    await repos.index_repo(cfg, deps, URL, state=file_state(cfg))

    fake_sync.tree = {"README.md": "# Readme", "a.md": "# A, revised"}
    result = await repos.index_repo(cfg, deps, URL, state=file_state(cfg))

    assert fake_sync.deleted == ["org-handbook--b", "org-handbook--a"]
    assert (result["deleted"], result["reindexed"]) == (["org-handbook--b"], ["org-handbook--a"])
    assert (result["indexed"], result["unchanged"]) == (["org-handbook--a"], 1)
    assert not (books_dir(cfg) / "org-handbook--b.md").exists()
    assert (books_dir(cfg) / "org-handbook--a.md").read_text() == "# A, revised"
    assert "org-handbook--b" not in load_manifest(cfg)["books"]


async def test_index_repo_never_overwrites_an_uploaded_document(cfg, deps, fake_sync):
    save_manifest(cfg, {"books": {"org-handbook--README": {"status": "indexed"}}})
    fake_sync.tree = {"README.md": "# Readme"}

    with pytest.raises(EnigramError, match="Documents not from"):
        await repos.index_repo(cfg, deps, URL, state=file_state(cfg))

    assert (fake_sync.deleted, fake_sync.indexed) == ([], [])


async def test_index_repo_without_markdown(cfg, deps, fake_sync):
    fake_sync.tree = {"main.py": "print()"}

    with pytest.raises(EnigramError, match="No Markdown or TypeScript"):
        await repos.index_repo(cfg, deps, URL, state=file_state(cfg))


async def test_index_repo_markdown_only_skips_the_code_graph(cfg, deps, fake_sync):
    fake_sync.tree = {"README.md": "# Readme"}

    result = await repos.index_repo(cfg, deps, URL, state=file_state(cfg))

    assert result["code"] == {"skipped": "no tsconfig.json in the repository"}
    assert fake_sync.code == []


async def test_index_repo_typescript_only_indexes_code(cfg, deps, fake_sync):
    fake_sync.tree = {"tsconfig.json": "{}", "src/main.ts": "bootstrap();"}
    graph = FakeCodeGraph()

    result = await repos.index_repo(
        cfg, deps, URL, "eval-v1", graph=graph, limit=2, state=file_state(cfg)
    )

    assert fake_sync.code == [(graph, URL, "eval-v1", 2, True)]  # inside the clone
    assert result["code"] == {
        "symbols": 3,
        "summaries": {"flows": 1},
        "commit_sha": "a" * 40,
        "store": str(cfg.repo_store / "aaaa.git"),
    }
    assert (result["files"], result["indexed"], result["report"]) == (0, [], None)
    assert fake_sync.indexed == []  # no Markdown: run_index never runs


async def test_index_repo_passes_the_workspace_schema_files_to_the_code_index(
    cfg, deps, fake_sync, tmp_path
):
    fake_sync.tree = {"tsconfig.json": "{}"}
    blobs = deps.new_blob_store()
    for name, text in {"db.sql": "CREATE TABLE t (id INT);", "Paper.pdf": "%PDF"}.items():
        (tmp_path / name).write_text(text)
        await blobs.put(name, tmp_path / name)

    await repos.index_repo(cfg, deps, URL, graph=FakeCodeGraph(), state=file_state(cfg))

    assert fake_sync.schema == [{"db.sql": "CREATE TABLE t (id INT);"}]


async def test_index_repo_indexes_markdown_and_code_from_one_clone(cfg, deps, fake_sync):
    fake_sync.tree = {"tsconfig.json": "{}", "README.md": "# Readme"}

    result = await repos.index_repo(cfg, deps, URL, graph=FakeCodeGraph(), state=file_state(cfg))

    assert len(fake_sync.code) == 1 and result["code"]["symbols"] == 3
    assert result["indexed"] == ["org-handbook--README"]


@pytest.mark.parametrize(
    ("tree", "graph", "stages"),
    [
        ({"README.md": "# R"}, None, ["clone", "scan", "docs"]),
        ({"tsconfig.json": "{}"}, FakeCodeGraph(), ["clone", "scan", "code"]),
        (
            {"tsconfig.json": "{}", "README.md": "# R"},
            FakeCodeGraph(),
            ["clone", "scan", "code", "docs"],
        ),
    ],
)
async def test_index_repo_reports_each_stage(cfg, deps, fake_sync, tree, graph, stages):
    fake_sync.tree = tree
    heard = []

    async def on_stage(name, detail):
        heard.append((name, detail))

    await repos.index_repo(cfg, deps, URL, graph=graph, on_stage=on_stage, state=file_state(cfg))

    assert [name for name, _ in heard] == stages
    assert heard[0][1] == {"stages": ["clone", "scan"]}  # before the scan, the rest is unknown
    assert heard[-1][1]["stages"] == stages
    assert heard[-1][1]["markdown"] == ("README.md" in tree)


async def test_index_repo_typescript_needs_postgres(cfg, deps, fake_sync):
    fake_sync.tree = {"tsconfig.json": "{}", "README.md": "# Readme"}

    with pytest.raises(EnigramError, match="Postgres"):
        await repos.index_repo(cfg, deps, URL, state=file_state(cfg))
    assert fake_sync.indexed == []


JS_TREE = {"package.json": "{}", "src/app.js": "x()", "README.md": "# Readme"}


async def test_index_repo_javascript_needs_code_javascript(cfg, deps, fake_sync):
    fake_sync.tree = JS_TREE

    result = await repos.index_repo(cfg, deps, URL, graph=FakeCodeGraph(), state=file_state(cfg))

    assert result["code"] == {"skipped": "no tsconfig.json in the repository"}
    assert fake_sync.code == []


async def test_index_repo_indexes_javascript_with_code_javascript(cfg, deps, fake_sync):
    cfg = dataclasses.replace(cfg, code_javascript=True)
    fake_sync.tree = JS_TREE

    result = await repos.index_repo(cfg, deps, URL, graph=FakeCodeGraph(), state=file_state(cfg))

    assert len(fake_sync.code) == 1 and result["code"]["symbols"] == 3
    assert result["indexed"] == ["org-handbook--README"]


async def test_index_repo_javascript_without_postgres_still_syncs_markdown(cfg, deps, fake_sync):
    cfg = dataclasses.replace(cfg, code_javascript=True)
    fake_sync.tree = JS_TREE

    result = await repos.index_repo(cfg, deps, URL, state=file_state(cfg))

    assert "Postgres" in result["code"]["skipped"]
    assert fake_sync.code == []
    assert result["indexed"] == ["org-handbook--README"]


async def test_index_repo_typescript_wins_with_code_javascript(cfg, deps, fake_sync):
    cfg = dataclasses.replace(cfg, code_javascript=True)
    fake_sync.tree = {**JS_TREE, "tsconfig.json": "{}"}

    with pytest.raises(EnigramError, match="Indexing a TypeScript repository"):
        await repos.index_repo(
            cfg, deps, URL, state=file_state(cfg)
        )  # no Postgres: the TypeScript rule, as before


async def test_index_repo_javascript_only_without_postgres_fails(cfg, deps, fake_sync):
    cfg = dataclasses.replace(cfg, code_javascript=True)
    fake_sync.tree = {"package.json": "{}", "src/app.js": "x()"}

    with pytest.raises(EnigramError, match="Postgres"):
        await repos.index_repo(cfg, deps, URL, state=file_state(cfg))


async def test_index_repo_names_javascript_when_nothing_is_found(cfg, deps, fake_sync):
    cfg = dataclasses.replace(cfg, code_javascript=True)
    fake_sync.tree = {"README.md": "# Readme"}
    result = await repos.index_repo(cfg, deps, URL, state=file_state(cfg))
    assert "package.json" in result["code"]["skipped"]

    fake_sync.tree = {"main.py": "print()"}
    with pytest.raises(EnigramError, match="No Markdown, TypeScript or JavaScript"):
        await repos.index_repo(cfg, deps, URL, state=file_state(cfg))


async def test_index_repo_checks_the_url_again(cfg, deps, fake_sync):
    with pytest.raises(EnigramError, match="not in REPO_HOSTS"):
        await repos.index_repo(
            cfg, deps, "https://intranet.local/org/handbook", state=file_state(cfg)
        )


@pytest.mark.parametrize(
    ("rel", "book"),
    [
        (".claude/skills/generate/SKILL.md", "org-app--.claude--skills--generate--SKILL"),
        (".github/ISSUE_TEMPLATE/bug_report.md", "org-app--.github--ISSUE_TEMPLATE--bug_report"),
        ("docs/v1.2/notes.md", "org-app--docs--v1.2--notes"),
    ],
)
def test_repo_book_keeps_dotted_directories(rel, book):
    # Path(...).stem used to cut everything after the last dot of a dotted directory.
    assert repos.repo_book("org-app", Path(rel)) == book


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_remote_head_for_a_branch_an_annotated_tag_and_a_missing_ref(tmp_path):
    from git_fixture import git_commit, git_repo

    origin = git_repo(tmp_path / "origin", {"README.md": "# One"})
    first = git_commit(origin, {"README.md": "# Two"}, "two")
    git = ["git", "-C", str(origin), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "tag", "-a", "v1", "-m", "release"], check=True)
    head = git_commit(origin, {"README.md": "# Three"}, "three")
    url = origin.as_uri()

    assert repos.remote_head(url, None) == head
    assert repos.remote_head(url, "main") == head
    assert repos.remote_head(url, "v1") == first  # peeled: the commit, not the tag object
    assert repos.remote_head(url, "nope") is None
    with pytest.raises(EnigramError, match="git ls-remote failed"):
        repos.remote_head((tmp_path / "missing").as_uri(), None)


async def test_delete_repo_job_orphans_notes_and_removes_store(cfg):
    from code_fakes import FakeAnnotations, FakeCodeGraph, fixture_graph

    from enigram.application.annotations import NewAnnotation, create_annotation

    graph, notes = FakeCodeGraph(fixture_graph()), FakeAnnotations()
    note = await create_annotation(
        cfg, graph, notes, NewAnnotation("symbol", "AppService.find", "x", 1), "web"
    )
    store = repo_store.store_path(cfg, graph.repos[1]["url"], None)
    store.mkdir(parents=True)
    graph.tokens[graph.repos[1]["url"]] = "sealed"

    result = await repos.delete_repo_job(cfg, graph, notes, 1)

    assert result == {
        "repo_id": 1,
        "url": "https://github.com/org/app",
        "annotations_orphaned": 1,
        "store_removed": True,
    }
    assert not store.exists() and graph.repos == {} and graph.tokens == {}
    assert (await notes.get(note.id)).status == "orphaned"
    with pytest.raises(EnigramError, match="No repository 1"):
        await repos.delete_repo_job(cfg, graph, notes, 1)
