---
title: Index a Git repository
sidebar_label: Git repositories
description: Index a repository's code graph and Markdown, re-index on every commit, and index private repositories.
---

# Index a Git repository

Add a repository on the **Pipeline** page (*Add source*), or with `POST /repos`:

```bash
curl -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"url": "https://github.com/org/app", "ref": "main"}' localhost:8080/repos
```

The worker makes a shallow clone of the default branch, or of the given branch or tag (names
only, not commit SHAs), then indexes two things:

| What | When | Result |
|---|---|---|
| **Markdown files** (`.md`, `.markdown`) | always | Copied to the [source files](../self-hosting/deployment.md#source-files) (the `BLOB_URL` bucket) as `<repo>--<path>.md` (e.g. `org-handbook--docs--onboarding`) and indexed like uploads. The document list says they come from a repository |
| **Code graph** | the repository has a `tsconfig.json`, or with `CODE_JAVASCRIPT=on` a `package.json`/`jsconfig.json` and JavaScript files | Symbols, calls, entry points, summaries and flows (below) |

## Limits and rules

- Only `https://` URLs on the hosts in `REPO_HOSTS` are cloned (default `github.com, gitlab.com,
  bitbucket.org, codeberg.org`). A private repository needs an [access token](#private-repositories).
- Symlinks, files over 1 MB and anything in `.git` are skipped; a repository with more than 500
  Markdown files is refused.
- Code: at most 2,000 files and 50,000 lines by default (`CODE_MAX_FILES`, `CODE_MAX_LOC`;
  `0` = no limit), TypeScript and JavaScript together (`.d.ts`, `*.min.js` and `*.bundle.js`
  not counted), because a `tsconfig.json` with `allowJs` indexes JavaScript as well. A
  TypeScript repository with many plain JavaScript files (build scripts, vendored libraries) may
  need higher limits. A larger repository fails before parsing. Raising them raises
  indexing time, memory and token cost (one summary per entry point), so check
  `MAX_TOKENS_PER_JOB` too.
- Secret-named files are skipped and secret-looking values redacted.
- The Docker image installs `git`; without Docker, `git` must be on the `PATH`.

## Re-syncing

Indexing the same URL again re-syncs it: unchanged files are skipped, changed files are deleted
and indexed again, and files no longer in the repository are deleted.

:::caution

As with [replacing a document](correcting-knowledge.md#replacing-a-document), manual graph edits
on entities a re-synced file shares may be lost. An uploaded document is never overwritten: a
name clash fails the job.

:::

## The code graph

### Projects and monorepos

Every project counts: each `tsconfig.json` outside `node_modules`, `dist`, `build` and test
folders, and the configs their `references` name (`apps/web/tsconfig.json`,
`packages/*/tsconfig.json`, Vite's `tsconfig.app.json`). They are merged into one graph with
paths from the repository root. Framework entry points are found per project folder. A call
between projects resolves when it goes through a relative import or a `paths` alias, not a
package name (there is no `node_modules`). The job result's `code.projects` lists them.

### JavaScript (experimental)

With `CODE_JAVASCRIPT=on`, a repository without a `tsconfig.json` gets a code graph when it has a
`package.json` or `jsconfig.json` and JavaScript files (`.js`, `.jsx`, `.mjs`, `.cjs`) outside
`node_modules`, build output and test folders. Each file belongs to its nearest `package.json` or
`jsconfig.json`; JavaScript a `tsconfig.json` does not include in a mixed repository is indexed the
same way. ESM and CommonJS (`require`, `module.exports`) are followed, as are imports between
workspace packages by name and `jsconfig.json` `paths`. Aliases set only in a webpack, Vite or
Babel config are not read (the repository's config is never run). Minified files, files over
10,000 lines, files that do not parse, and `.vue`/`.svelte` files are skipped and counted in
`code.files_skipped`. Without Postgres a JavaScript repository's Markdown still syncs and the
result says why the code graph was skipped. A job whose graph ends up empty carries a
`code.warning`. Accuracy on JavaScript is not measured yet, which is why the flag is off by
default.

### What is extracted

The `tools/ts-graph` sidecar (Node 22, ts-morph) reads the code without running or installing
anything from the repository:

- symbols, calls, injections and environment reads;
- entry points:

| Framework | Entry points |
|---|---|
| NestJS | Routes, `@Cron`, events, jobs, `bootstrap` |
| Next.js (App Router) | Pages, route handlers, middleware, server actions |
| Express | Routes with their mount paths |
| None recognised | The exported functions nothing in the repository calls, marked `root` |

### SQL tables and PII marks

The `.sql` files of a repository with a code graph add symbols of kind `table` and `column`: the
files of a migrations folder are applied in path order, and any other `.sql` file stands alone.
A migrations folder next to a schema `.sql` file is skipped. A column sits on the line that
defines it, and a foreign key adds a `references` edge to its table. The job result's
`code.ddl` counts the files, statements, unparsed statements and tables.

A database whose schema is not in the repository, or that several repositories share, can be
uploaded once per workspace, with *Add source → Schema (.sql)* on the Pipeline page or with
`POST /schema` and a `.sql` file (a `pg_dump --schema-only`, or the
migrations joined in order). Every repository's next code index reads it after its own `.sql`
files, as `workspace-schema/<name>.sql`: at the end of the repository's last sequence of the
same dialect, so its `CREATE TABLE` replaces a table of that name and its `ALTER TABLE` adds to
one; without such a sequence it stands alone. The dialect comes from the file name, as for
repository files (`clickhouse.sql`), else Postgres. The table edges and PII marks below apply to
those tables too. Uploading or deleting a file queues an index of every repository in the
workspace (trigger `schema`); `code.ddl.uploaded` counts the files read. `read_file` cannot open the file, which is not in Git, and says so; `find_symbol`
shows each table's statement.

SQL strings in the code link symbols to those tables. A string passed to `rawQuery`, `query`,
`execute`, `raw`, a `sql` tag or Prisma's `$queryRaw` family adds a `reads_table` or
`writes_table` edge from the function to each table the SQL names. INSERT, UPDATE, DELETE and
MERGE targets count as written. A `${...}` hole alone on its line is left out, so a table that
only appears inside such a fragment is not seen.

Prisma client calls add the same edges when the repository has a `schema.prisma`. In
`prisma.client.sessionLink.deleteMany(...)`, `sessionLink` is the accessor of model `SessionLink`,
whose table is its `@@map` name (`session_link`). The `find*`, `count`, `aggregate` and `groupBy`
operations read; `create*`, `update*`, `upsert` and `delete*` write. Nested writes inside
`create`/`update` data are not seen, and other ORMs (TypeORM, Mongoose) are not read. `find_symbol` on a table lists the code that reads and
writes it, and `code.sql` in the job result counts the strings, how many parsed, and the edges.
On umami, 122 of 144 strings parsed, giving 161 edges.

A column whose name marks it as personal data gets the decorator `pii:<category>`
(`pii:email_address`, `pii:credential`). The marks come from name rules taken from
NVIDIA/auto-ontology: only names are read, never values, and a vague name (`data`, `info`) is
not marked. The symbol page shows the mark, and [`check_change`](mcp.md#check_changediff-repo-ref)
lists the touched columns that carry one.

With `PII_LLM=on`, the chat model also judges the columns the rules leave open: one call per
table, with the table name and the column names and types. A table that has not changed since the
last index keeps its marks without a call. On umami this caught 10 of 12 clearly personal columns
where the rules alone caught 1. It cost about 24k tokens, and it also marks pseudonymous ids
(`session_id`, `user_id`, click ids). Off by default.

### Summaries and flows

The generator then writes a summary of every symbol an entry point reaches and a step-by-step
flow per entry point. Both are cached by body hash, so a re-index only pays for what changed.
The job result has a `code` block with the counts, the share of calls that resolved and the
tokens spent.

### Code embeddings

After the summaries, every symbol's text (name, signature, decorators, the first 2,000 characters
of its body) and every summary is embedded with `CODE_EMBED_MODEL` (default `voyage-code-4`,
`CODE_EMBED_DIM` 1024) into the `code_embeddings` table, once per text hash. The job result's
`code.embeddings` counts `embedded`, `cached` and `pruned`.

The agent's `search_code` lists the symbols the question names exactly (`getWebsiteStats`,
`AuthService.login`) first, then the nearest vector hits, so a question that shares no words with
the code still finds it. Full-text hits are not mixed in: on the umami retrieval set they pushed
right vector hits out of the top 6 (plans/retrieval-accuracy.md, R1). The top 20 are then
reranked by `CODE_RERANK_MODEL` (default `rerank-2.5`, one Voyage call of about 4.5k tokens per
search; `off` turns it off), and the first 6 are shown. When the rerank call fails, the vector
order stays. With no vectors, or when the embedding call fails, it searches full text only. Changing `CODE_EMBED_DIM` needs
`DROP TABLE code_embeddings` and a re-index (the API refuses to start otherwise).

### How the code agent answers

`query --scope code [--repo <url>]` (and the Technical chat agent) answers with an agent whose
first tools are the code graph: search, symbols with their decorators, guards and module wiring,
entry-point flows. It then reads only the lines the graph pointed at, from a clone at the indexed
commit, and cites `file:start-end@sha`.

## From the command line

```bash
cd tools/ts-graph && npm ci && cd -     # once, without Docker
uv run enigram repo https://github.com/ranggaaprilio/nestjs-boilerplate --ref eval-v1 [--limit 3]
uv run enigram query --scope code "Can an unconfirmed user log in?"
```

`enigram repo` indexes one repository without the API and writes the result to
`data/reports/repo-index-<ts>.json`; `--limit N` summarises only the first N entry points and
embeds only the summarised symbols. It also keeps a bare partial clone of the repository in
`REPO_STORE` (default `DATA_DIR/repos`; blobs are fetched on first read), which the code agent
reads from. An API whose `REPO_STORE` is empty clones the repository on its first code question.

### Compare two indexes

```bash
uv run enigram repo-fingerprint <url> [--ref <ref>]
```

It prints one SHA-256 for the stored symbols, edges and entry points each, with their number, and one
for the whole graph. Equal digests mean the same graph: each symbol has the same lines and code hash,
and each edge joins the same two symbols. Summaries, embeddings, notes and the time of the index do
not count, and nothing calls a model. Compare only digests that start with the same version, such as
`eg-graph-v1`.

## Re-indexing on every commit

Each index job compares the new commit with the previous index of the same URL and ref:

| Reported | Meaning |
|---|---|
| `files_changed` | Blob SHA differs, added or removed |
| `files_affected` | Those plus every file that imports them, transitively |
| `symbols_changed` | Recorded in `code_symbol_changes` |

It then runs the [note staleness check](notes.md#staying-current). The parse is always a full one
(seconds, no tokens); summaries are rebuilt only where a body hash changed.

Two triggers start a job without anyone clicking:

### Webhook

1. Create a secret: `POST /repos/{id}/secret` (with your key), or **Settings → Setup** in the web
   UI. It is shown once.
2. **GitHub** (Settings → Webhooks): add `https://<host>/repos/{id}/webhook`, content type
   `application/json`, that secret, push events only.
   **GitLab**: the same URL as a push-event webhook, with the secret as its token.

The path is open (no Bearer key) and checks `X-Hub-Signature-256` or `X-Gitlab-Token` instead. A
laptop needs a tunnel (`cloudflared tunnel --url http://localhost:8080` or `ngrok http 8080`).

### Polling

The worker runs `git ls-remote` on every indexed repository every `REPO_POLL_SECS` seconds
(default 120, `0` = off) while its queue is empty, and queues a job when the head moved.

### What gets recorded

Neither trigger queues anything when the pushed head is already indexed or a job for that URL is
queued. The job result records `trigger` (`manual`, `webhook` or `poll`), `pushed_at`,
`received_at`, `expected_sha`, `code.commit_at` and `code.staleness`.

:::tip[Cost]

Automatic re-indexing spends summary tokens on every changed flow; the
[token caps](../self-hosting/deployment.md#token-caps) bound what a job and a day may cost.

:::

## Snapshots of older versions

An index follows its branch, so the previous state is gone after each re-index. A snapshot keeps the
code graph of one branch or tag next to it, for questions such as "what does this route call in the
version in production?" or "which routes changed since `v1.0`?". A maintainer makes one, for a
repository that is already indexed:

```bash
curl -H "Authorization: Bearer $KEY" -H 'content-type: application/json' \
  -d '{"ref": "v1.0"}' localhost:8080/repos/<id>/snapshots
```

or `uv run enigram repo <url> --ref v1.0 --snapshot`. Read it with the [MCP tools](mcp.md#older-versions)
or `GET /repos/{id}/diff?from=v1.0`.

- Only the graph is stored: no summaries, embeddings or Markdown, so it costs no tokens.
- Questions in the web UI and `query_knowledge_base` do not use snapshots, and notes stay with the
  repository.
- Webhooks and polling do not update a snapshot. Make it again to read a branch or tag that moved.
- A repository has at most 5. `DELETE /repos/{id}` with the snapshot's id removes one, and deleting
  the repository's last index removes them all.
- The [uploaded schema files](#sql-tables-and-pii-marks) are read as they are when it is made.

## Deleting a repository

`DELETE /repos/{id}` removes the code graph and the clone. The repository's notes become
`orphaned`, never deleted. Its Markdown documents stay; delete them with
`DELETE /documents/{book}`.

## Private repositories

Give a read-only personal access token on the Pipeline page (*Add source* → *Access token*) or as `token` in
`POST /repos`:

- **GitHub**: a fine-grained token with *Contents: read* on that repository.
- **GitLab**: a token with `read_repository`.

It needs `REPO_CREDENTIALS_KEY` (make one with `uv run enigram repo-key` and put it in `.env`)
and, when `ENIGRAM_API_KEYS` is set, the `admin` role.

How the token is kept:

- Per repository URL and workspace (table `repo_credentials`), encrypted with
  `REPO_CREDENTIALS_KEY` (Fernet).
- Never in the job payload, a log line, an API response or a git config file: git receives it as
  an HTTP header through environment variables, and git errors are scrubbed of it.
- Clone, re-sync, webhook re-index and polling all use it. Index the URL again without a token to
  keep the stored one, or with a new token to replace it. Deleting the repository's last ref
  deletes it.
- The agent's store of a private repository is a full clone (not a partial one), so answering
  never needs the token.

:::warning

Changing or losing `REPO_CREDENTIALS_KEY` makes the stored tokens unreadable: re-sync jobs fail
with a message to add the repository again with its token.

:::
