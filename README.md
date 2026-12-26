<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img src="docs/assets/logo-light.svg" alt="Enigram logo" width="88" height="88">
  </picture>
</p>

<h1 align="center">Enigram</h1>

<p align="center">
  <strong>Ask your codebase and its docs. Get answers pinned to the commit, with your team's notes on top.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-alpha-orange" alt="Status: alpha">
  <a href="https://github.com/ranggaaprilio/enigram/actions/workflows/ci.yml"><img src="https://github.com/ranggaaprilio/enigram/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--only-blue" alt="License: AGPL-3.0-only"></a>
  <img src="https://img.shields.io/badge/MCP-Claude%20Code-black" alt="MCP: Claude Code">
  <img src="https://img.shields.io/badge/self--hosted-Postgres-336791" alt="Self-hosted on Postgres">
</p>

<p align="center">
  <a href="#quickstart-docker">Quickstart</a> ·
  <a href="#supported-today">Supported today</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#where-your-data-goes">Your data</a> ·
  <a href="https://ranggaaprilio.github.io/enigram/"><strong>Documentation</strong></a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshot-chat-dark.png">
    <img src="docs/assets/screenshot-chat-light.png" alt="The Chat page: a question about who may call the /users endpoints, answered by the Technical agent with a source pinned to file:line@sha, then a panel of the Business rules and QA agents" width="900">
  </picture>
</p>

> [!WARNING]
> **Enigram is alpha software.** Expect breaking changes to the API, the CLI, the MCP tools and
> the database schema between versions, and rough edges in the UI. Do not rely on it for anything
> critical yet, and back up your Postgres before upgrading. Code support is **TypeScript only**,
> with entry points for **NestJS, Next.js and Express**: see [Supported today](#supported-today).

Enigram indexes a TypeScript repository (a code graph built with ts-morph, plus a summary and a
step-by-step flow per entry point) and its Markdown and PDF documents, and answers questions with
citations pinned to the indexed commit (`file:line@sha`). People can attach notes to symbols:
notes take precedence over code and documents in every answer, are flagged when the code under
them changes, and every sentence of an answer shows where it came from (`[code]`, `[summary]`,
`[human]`, `[document]`). It is used from a web UI, REST, the CLI and MCP (Claude Code). By default
the models are online, DeepSeek (chat) and Voyage (embeddings); any OpenAI-compatible endpoint can
replace either. Documents go through [LightRAG](https://github.com/HKUDS/LightRAG) (GraphRAG).

## Why Enigram

DeepWiki, Sourcegraph, Greptile, Swimm and Copilot already explain code with citations, and several
offer MCP access. What Enigram combines:

- Human notes take precedence inside answers, and each sentence carries an origin badge.
- Code citations are pinned to a commit, so they stay checkable after the code moves on.
- Notes go stale on their own: `needs_verification` when the symbol's body *or* a callee changes,
  `orphaned` (with relink candidates) when the symbol disappears.
- Docs-vs-code conflict detection lists document passages that contradict the code.
- Open source (AGPL-3.0-only) and self-hosted: the index, notes and clones stay in your Postgres.

Accuracy against a coding agent with repository access is being evaluated
([How evaluation works](docs/evaluation/how-it-works.md));
there is no verdict yet.

## Supported today

| | Supported | Not yet |
|---|---|---|
| Code | TypeScript projects with a `tsconfig.json` (monorepos too: every project is merged into one graph) | Other languages. A repository without a `tsconfig.json` gets its Markdown indexed, not its code, unless `CODE_JAVASCRIPT=on` (experimental, see [Repositories](docs/guides/repositories.md#javascript-experimental)) |
| Entry points | **NestJS** (routes, `@Cron`, events, jobs, `bootstrap`), **Next.js** App Router (pages, route handlers, middleware, server actions), **Express** (routes with their mount paths) | Other frameworks: their flows start from the exported functions nothing in the repository calls, so summaries and flows are coarser |
| Documents | Markdown and PDF | Other formats |
| Models | DeepSeek (chat) and Voyage AI (embeddings) by default; any OpenAI-compatible chat or embedding endpoint (OpenAI, OpenRouter, Ollama, vLLM, ...), see [Model providers](docs/getting-started/model-providers.md). Accuracy is measured on DeepSeek and one other chat model ([results](docs/evaluation/how-it-works.md#other-chat-models)) | Native Anthropic or Gemini SDKs; a non-Voyage embedding endpoint is unit-tested only |
| Size | Up to 2,000 TypeScript and JavaScript files and 50,000 lines per repository by default (`CODE_MAX_FILES`, `CODE_MAX_LOC`) | Larger repositories without raising them |

Details: [Index a Git repository](docs/guides/repositories.md).

## How it works

```mermaid
flowchart LR
  repo["Git repository<br/>TypeScript code"] --> cg["Code graph<br/>ts-morph"]
  cg --> sum["Summaries and flows<br/>per entry point"]
  docs["Markdown and PDF<br/>documents"] --> rag["LightRAG<br/>entity graph"]
  notes["Team notes<br/>on symbols"] --> pg[("Postgres<br/>+ pgvector")]
  cg --> pg
  sum --> pg
  rag --> pg
  pg --> agents["Agents<br/>Technical · Business · QA · Overview"]
  agents --> out["Answers with citations<br/>file:line@sha · origin per sentence"]
  out --> ui["Web UI · REST · CLI · MCP"]
```

Notes beat code and documents in every answer. When the code under a note changes, the note is
flagged for review; when the symbol is gone, it is orphaned with relink candidates.

## Quickstart (Docker)

Prerequisites: Docker, a [DeepSeek](https://platform.deepseek.com) API key and a
[Voyage AI](https://www.voyageai.com) API key.

```bash
git clone https://github.com/ranggaaprilio/enigram && cd enigram
cp .env.example .env    # fill in LLM_API_KEY and VOYAGE_API_KEY
docker compose up -d --build
```

Open http://localhost:3000, go to Pipeline, choose Add source, add
`https://github.com/brocoders/nestjs-boilerplate` and wait until its row says *Synced*. Then ask a
code question, e.g. "Can an unconfirmed user log in?". The same with curl:

```bash
curl -H 'content-type: application/json' \
  -d '{"url": "https://github.com/brocoders/nestjs-boilerplate"}' localhost:8080/repos
curl localhost:8080/jobs/<id>   # job.id from the response above; until "status": "done"
curl --max-time 180 -H 'content-type: application/json' \
  -d '{"question": "Can an unconfirmed user log in?", "scope": "code"}' localhost:8080/query
```

- Indexing a repository spends DeepSeek tokens on summaries, capped per job by
  `MAX_TOKENS_PER_JOB` (see [Token caps](docs/self-hosting/deployment.md#token-caps)).
- The API and Postgres listen on 127.0.0.1 only. With no `ENIGRAM_API_KEYS` every route is open,
  so set keys (see [API keys](docs/self-hosting/access-control.md#api-keys)) before `API_BIND=0.0.0.0`.
- An existing `pgdata` volume keeps the password it was created with; keep that password in
  `.env`.

## Where your data goes

Do not index code you are not allowed to send to these providers. To keep it in-house, point
`LLM_BASE_URL` and `EMBED_BASE_URL` at a local server (see
[Model providers](docs/getting-started/model-providers.md)).

| Destination | When | What is sent |
|---|---|---|
| DeepSeek, or the `LLM_BASE_URL` endpoint | always | Document chunks (entity extraction), code bodies (summaries and flows), questions, retrieved context, note texts, judge prompts |
| Voyage AI, or the `EMBED_BASE_URL` endpoint | always | Document chunks, memories, code summaries and symbols (embeddings) |
| TypeSafe Jev | only with `DECISION_PROVIDER=jev` and `TYPESAFE_API_KEY` | The question, evidence, code bodies, claims and note texts (see [Decision layer](docs/reference/decision-layer.md)) |
| Git hosts in `REPO_HOSTS` | `POST /repos`, re-syncs, polling | `git` clone, fetch and `ls-remote` requests |
| Hugging Face | the first PDF | Download of Docling's layout models (nothing is uploaded) |

Postgres, `data/` (uploads, parsed chunks, reports) and the repository clones stay on your
machine. Secret-named files are skipped and secret-looking values are redacted before any
provider call.

## Documentation

Read it at **https://ranggaaprilio.github.io/enigram/**, or as Markdown in [`docs/`](docs/):

| Topic | Where |
|---|---|
| Run without Docker, index storage, reset | [Run without Docker](docs/getting-started/local-setup.md) |
| Other chat and embedding providers | [Model providers](docs/getting-started/model-providers.md) |
| The web UI, page by page | [Web UI tour](docs/guides/web-ui.md) |
| Index a Git repository, re-index on every commit, private repositories | [Git repositories](docs/guides/repositories.md) |
| Team notes: types, verification, staleness, conflicts | [Team notes](docs/guides/notes.md) |
| Correcting the graph, replacing a document | [Correcting answers](docs/guides/correcting-knowledge.md) |
| Use from Claude Code (MCP), agent memory, proposals | [Claude Code (MCP)](docs/guides/mcp.md) |
| Check pull requests against the team's notes | [Pull requests](docs/guides/pull-requests.md) |
| Command line: index documents, quality report, ask | [Command line](docs/guides/cli.md) |
| Run as a service: workspaces, token caps | [Deployment](docs/self-hosting/deployment.md) |
| API keys, roles, sign-in | [Access control](docs/self-hosting/access-control.md) |
| Every endpoint, role and decision | [HTTP API](docs/reference/http-api.md), [Roles](docs/reference/roles.md), [Decision layer](docs/reference/decision-layer.md) |
| Golden set and evaluation runs | [How evaluation works](docs/evaluation/how-it-works.md), [Golden set](docs/evaluation/golden-set.md) |
| UI design reference | [Design](docs/project/design.md) |

Design plans and decision records are in [`plans/`](plans/).

## Development

The backend is in `apps/api/`, the UI in `apps/web/`; run commands from the repository root (see
CONTRIBUTING.md for the layout, `make` for shortcuts, and [Run without Docker](docs/getting-started/local-setup.md)
for a setup without Docker).

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest -m "not live and not docling"   # fast unit tests
uv run pytest                                  # + Docling, + live APIs when both keys are set
```

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Every contributor signs the CLA ([`CLA.md`](CLA.md)); the
CLA bot asks on your first pull request. CI (lint, tests, image builds) must pass before a merge.

## License

Copyright (c) 2026 Rangga Aprilio Utama and contributors.

Enigram is licensed under the GNU Affero General Public License v3.0 only ([`LICENSE`](LICENSE)).
If you run a modified version as a network service, AGPL section 13 requires offering its source
to its users. Contributions require the CLA ([`CLA.md`](CLA.md)). "Enigram" and its logo are not
covered by the license: see [`TRADEMARK.md`](TRADEMARK.md). Third-party licenses:
[`docs/project/third-party-licenses.md`](docs/project/third-party-licenses.md).
