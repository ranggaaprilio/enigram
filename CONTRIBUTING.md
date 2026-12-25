# Contributing to Enigram

Thanks for considering a contribution. Enigram is licensed under the GNU AGPL-3.0 (see
`LICENSE`). This page covers what you need to know before opening a pull request.

## Contributor License Agreement (required)

Before your first pull request can be merged you must agree to the Enigram Individual
Contributor License Agreement in [`CLA.md`](CLA.md). You keep the copyright on your work; the
CLA gives the project owner a perpetual license to it, including the right to distribute it
under other terms. That is what lets the project offer licenses other than AGPL-3.0 in the
future without having to track down every contributor. The CLA tool asks you to agree once, on
your first pull request; it blocks merging until you do. To agree, comment on the pull request
with exactly `I have read the CLA Document and I hereby sign the CLA`. Comment `recheck` to
re-run the check.

If you contribute on behalf of your employer, make sure your employer allows it (CLA section 4).

## Before You Start

- **Open an issue first** for anything beyond a small fix, so the design can be discussed before
  code is written. Say which problem the change solves.
- Check the open issues and pull requests to avoid duplicate work.

## Repository Layout

A monorepo with two apps; run every command from the repository root.

```
apps/api/        Python backend: API, worker, CLI, MCP server (package `enigram`)
apps/web/        React UI (own package.json and lockfile)
pyproject.toml   uv workspace root: shared ruff/pytest config, one uv.lock and .venv
Makefile         shortcuts for both apps (`make` lists them)
eval/            hand-written golden questions
docs/            user documentation (Markdown), published by website/
website/         Docusaurus site for docs/ (own package.json and lockfile)
plans/           design plans and decision records (not published)
data/            runtime data (gitignored); .env sits next to it
```

## Development Setup

Prerequisites: [uv](https://docs.astral.sh/uv/), Node 22.22 or newer (`.node-version`),
Docker (for Postgres), and DeepSeek and Voyage API keys (see the README).

```bash
uv sync
cp .env.example .env            # fill in LLM_API_KEY and VOYAGE_API_KEY
docker compose up -d postgres
uv run enigram check
npm --prefix apps/web install
uv run pre-commit install       # git hooks: ruff, tsc, commit-message lint
```

`make install` runs `uv sync`, the npm install and the hook install in one go.

## Checks That Must Pass

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest -m "not live and not docling"   # fast unit tests
npm --prefix apps/web test && npm --prefix apps/web run build
```

The same as `make lint test web-build`. CI runs these checks on every pull request, plus the
Postgres tests (`-m postgres`), the `tools/ts-graph` tests and both Docker image builds.
`tools/smoke` asks one question in a real browser against a running stack; it is not in CI.

Run the slower integration tests when your change touches parsing or the LLM path:
`uv run pytest` (needs the Docling models and, for the `live` tests, both API keys; they spend tokens).

## Pull Requests

- One change per pull request; keep refactors separate from behavior changes.
- Add or update tests for what you change. New behavior without a test will be asked for one.
- Match the surrounding code: comment density, naming, and the existing style. Do not
  reformat or "improve" code you did not need to touch.
- Update the page under `docs/` when you change a command, an endpoint, an environment
  variable, or an MCP tool. Preview the site with `npm --prefix website install` once, then
  `npm --prefix website start` (http://localhost:3000/enigram/); `npm --prefix website run build`
  fails on a broken link.
- Describe *why* in the pull request, not only *what*; link the issue.
- Commit messages follow the existing history: `feat:`, `fix:`, `docs:`, `test:`, with an
  optional scope such as `fix(web): …`. The `commit-msg` hook rejects anything else.

## Reporting Security Issues

Do not open a public issue for a vulnerability. Email rangga04aprillio@gmail.com with the details
and give us a reasonable time to respond before any disclosure.

## Trademarks

"Enigram" and its logo are not covered by the AGPL-3.0 license. See `TRADEMARK.md` for what
you may and may not do with the name.

## Code of Conduct

Be respectful and constructive. Maintainers may remove comments, commits, issues, and
contributors that do not meet that bar.
