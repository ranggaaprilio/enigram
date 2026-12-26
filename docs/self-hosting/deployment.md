---
title: Run as a service
sidebar_label: Deployment
description: The Docker Compose services, workspaces, and the token caps that bound what Enigram may spend.
---

# Run as a service

`docker compose up -d --build` starts:

| Service | Does | Address |
|---|---|---|
| `postgres` | pgvector/pgvector:pg17: the index, the job queue, notes, query traces | 127.0.0.1:5432 |
| `api` | The HTTP API and MCP over HTTP | 127.0.0.1:8080 (`API_BIND`) |
| `worker` | Runs index jobs one at a time, for every workspace | |
| `web` | The web UI (nginx), proxying `/api/*` to the API | http://localhost:3000 (`WEB_BIND`) |

Uploads land in the `BLOB_URL` bucket (see [Source files](#source-files));
the worker indexes them with the same pipeline as `enigram index`, and every query is stored with
its retrieval trace.

- Postgres holds the job queue and the whole index, so the API sees what the worker indexed.
- The image also carries Node and the `tools/ts-graph` sidecar.
- The first PDF downloads Docling's layout models into the `model-cache` volume.
- Do not run `enigram index` on the host while the worker runs: both would write the same index.

Without Docker, run `uv run enigram api` and `uv run enigram worker` next to
`docker compose up -d postgres`. Only one worker runs, for every workspace; a second one exits. A
worker from before workspaces locked only its own `WORKSPACE`: stop it before starting this one
(`docker compose up -d --build` replaces it).

:::danger[Before you publish a port]

With no `ENIGRAM_API_KEYS` every route is open. Set [API keys](access-control.md#api-keys) before
`API_BIND=0.0.0.0`. The API speaks plain HTTP: on an untrusted network put TLS in front (a reverse
proxy or Tailscale).

:::

## Try the API

```bash
export AUTH="Authorization: Bearer <key>"   # skip -H "$AUTH" when no keys are set
curl -H "$AUTH" -F file=@paper.pdf localhost:8080/documents
curl -H "$AUTH" localhost:8080/documents
curl -H "$AUTH" --max-time 180 -H 'content-type: application/json' \
  -d '{"question": "Which datasets does the paper use?"}' localhost:8080/query
curl -H "$AUTH" localhost:8080/queries/1
```

Every endpoint is listed in the [HTTP API reference](../reference/http-api.md).

## Workspaces

A workspace is a separate knowledge base: its own documents, graph, repositories, notes, query
log and daily budget. An owner creates one in the web UI's sidebar or with `POST /workspaces`.

- A request works on the workspace named in its `X-Enigram-Workspace` header (404 for an unknown
  name). Without one, it goes to the key's default workspace, or to the process `WORKSPACE`
  without keys.
- The files of a workspace other than the process one live in `data/workspaces/<name>/`.
- `/health` stays on the process workspace; `/mcp` picks one per tool call (see
  [Claude Code (MCP)](../guides/mcp.md#workspaces)); the webhook finds its repository in any
  workspace.
- One worker runs the jobs of every registered workspace, oldest first, each with that
  workspace's files and index.

Two things are shared:

- **The Git clone cache** (`REPO_STORE`, default `data/repos`) holds one clone per repository URL
  and ref for every workspace. What is indexed from it stays in the workspace that asked. The
  API reads source code from it. When the API has no disk shared with the worker, the API clones
  a repository on its first code question (and fetches when the worker indexed a newer commit),
  then reuses the clone; the log records `clone for reading took N s`. A private repository then
  needs the same `REPO_CREDENTIALS_KEY` in the API as in the worker.
- **Memory.** A workspace's LightRAG engine opens in the API on its first document question and
  stays open. With Postgres storage one small workspace measured about 25 MiB (473 MiB API with
  one engine, 498 MiB with two); a workspace with a large graph costs more.

## Source files

Uploaded documents and the Markdown synced from repositories are kept by file name in the
S3-compatible bucket `BLOB_URL=s3://bucket/prefix` names (required), under
`<prefix>/<workspace>/books/<file>`. The API keeps no uploads on its disk (only a temporary copy
during the request), and the worker copies each file to a temporary folder to parse it.
Credentials come from the standard AWS variables (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
`AWS_REGION`, or an instance role); `AWS_ENDPOINT_URL` points at MinIO, SeaweedFS or another
S3-compatible store. Compose passes them from `.env`. enigram never creates the bucket.

Older versions kept these files in `data/books/` (and `data/workspaces/<name>/books/`), and the
app does not read them any more. Copy them first, for example
`aws s3 sync data/books s3://bucket/prefix/default/books/` (and each
`data/workspaces/<name>/books/` to `.../<name>/books/`). A document whose file was not copied stays indexed and can be
deleted, but the document list shows no file name for it.

## Run the API without a shared disk

With the defaults the API and the worker share `./data`. On a platform without shared disks
(Cloud Run, ECS Fargate, Kubernetes without a ReadWriteMany volume), or to run several API
replicas, the API needs none:

- Source files in a bucket (`BLOB_URL`, see [Source files](#source-files)).
- The manifest, parsed chunks, index, jobs and chats are in Postgres.
- The code agent clones a repository in the API container on its first code question
  (`REPO_STORE` can be a temporary folder).
- The worker's `DATA_DIR` is a cache (Docling conversions, repository clones). Losing it costs
  a re-parse or a re-clone, nothing else.

`docker-compose.stateless.yml` runs this shape locally, with SeaweedFS as the bucket:

```bash
docker compose -f docker-compose.yml -f docker-compose.stateless.yml up -d --scale api=2
```

The API then has no published port: open the UI on http://localhost:3000, whose nginx spreads
`/api` calls over the replicas. Run exactly one worker.

On shutdown (SIGTERM) the API stops taking requests and gives open connections
`SHUTDOWN_GRACE_SECS` (default 30) to finish, then gives chat answers still running the same
again. An answer still running after that is stored as failed ("The server restarted before this
answer finished"). Give the container at least twice the grace period plus a few seconds before
it is killed:

- Compose: `stop_grace_period` (the overlay sets 70 s).
- Kubernetes: `terminationGracePeriodSeconds`.
- Cloud Run kills 10 s after SIGTERM, so set `SHUTDOWN_GRACE_SECS=4` there.

## Failed jobs

The worker tries a job again when its failure may pass by itself: a timeout, a lost connection, a
429 or a 5xx from a provider, git not reaching the host, or document chunks the engine left
undone (finished ones are skipped). It waits 1 minute, then 5; after the third attempt the job is
`failed`. Meanwhile it is `queued` with the `error`, `attempts` and `run_after` in
`GET /jobs/{id}`, and other jobs run. Anything else (a wrong token, no such branch, a parse error)
fails at once, and so does a graph edit.

A `failed` job says in `fix` what to do, when the cause is known: check the branch name, replace
a token, raise a cap, sync again later.

A job that was running when the worker stopped starts again with the worker, and that counts as
an attempt: a job that crashes the worker three times is `failed`. Three restarts by hand during
one long job have the same effect; queue it again then.

## Token caps

Every chat-model call (LightRAG extraction and answers, summaries, the code agent, judges) and
every code embedding is counted, and three caps bound the spend. `0` turns one off.

| Variable | Default | Effect |
|---|---|---|
| `MAX_TOKENS_PER_JOB` | 2,000,000 | Per attempt: a worker job that crosses it stops with status `budget_exceeded`. Its partial result is kept; summaries already saved are reused when it is queued again |
| `DAILY_TOKEN_BUDGET` | 20,000,000 | Jobs and queries together, per workspace and UTC day. When used up, queued jobs finish as `budget_exceeded` without running, and `POST /repos`, the webhook, `POST /query` and MCP `query_knowledge_base` answer 429 |
| `PER_KEY_DAILY_TOKENS` | 2,000,000 | Per API key name and UTC day on the query path (`/query`, MCP): 429 once used up, so a leaked key cannot burn the budget |

- A query that crosses what is left mid-answer also gets 429 (the tokens it spent still count).
- `DAILY_TOKEN_BUDGET` counts per workspace, so N workspaces can spend up to N times it in a day;
  there is no global cap.
- Usage is recorded in `enigram_token_usage` per day, source (`job:<kind>`, `query`, `chat`) and
  key. The Dashboard shows it. The CLI (`enigram repo`, `enigram query`, `enigram golden`) is not
  metered.
- A `budget_exceeded` job is re-queued by hand (upload or `POST /repos` again) once the budget
  allows.

## Export and import

What people and agents wrote (notes, glossary terms, memories) lives only in Postgres; everything
else can be indexed again. An admin's key saves it as a file, and adds it to another workspace or
server:

```bash
curl -fsS -H "Authorization: Bearer $KEY" -H "X-Enigram-Workspace: default" \
  http://localhost:8080/knowledge/export > knowledge.json

curl -fsS -H "Authorization: Bearer $KEY" -H "X-Enigram-Workspace: other" \
  -H "Content-Type: application/json" --data-binary @knowledge.json \
  http://localhost:8080/knowledge/import
```

:::warning

The file holds the memories of every key, as an admin can read them. Keep it as private as the
database. To pass it on without them, remove its `memories` list.

:::

- **Index the repositories first.** They are matched by URL and ref (or by URL alone when there is
  only one). Notes on a repository that is not indexed are left out and named in the answer;
  import the file again once it is. Links of a term to such code are left out for good.
- **An import only adds.** What the workspace has is skipped, so importing twice doubles nothing,
  and changes made since the export are not undone. A term is recognised by its name.
- **Notes are checked against the code**, as after a re-index: changed code makes a note *needs
  verification*, a symbol that is gone makes it *orphaned*.
- Authors, verifiers and dates are kept as they are in the file, unchecked: import only files you
  trust. A memory keeps the name of its
  key; an agent finds it again with a key of that name.
- No chat model is called. Memories are embedded again.
- Not in the file: a note's change history, which memory a note was made from, chats, traces,
  members and keys. It does not replace a backup of the database.

## Production checklist

- [ ] [API keys](access-control.md#api-keys) set, or [sign-in](access-control.md#sign-in) with an
  OpenID Connect provider.
- [ ] TLS in front of the API and the web UI.
- [ ] A managed Postgres with the `vector` extension and `POSTGRES_SSL_MODE=require`, or backups
  of the `pgdata` volume.
- [ ] Token caps that match your budget.
- [ ] `REPO_CREDENTIALS_KEY` kept somewhere safe if you index private repositories.
