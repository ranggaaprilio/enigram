---
title: Use from Claude Code (MCP)
sidebar_label: Claude Code (MCP)
description: Connect Claude Code to Enigram over MCP, locally or over HTTP, with agent memory, notes and conflicts.
---

# Use from Claude Code (MCP)

Enigram is an MCP server. Connect it to Claude Code (or any MCP client) and the agent can ask the
knowledge base, keep its own memory, read and propose notes, and see what changed in the code.

## Connect

### Over HTTP (recommended)

The HTTP API serves the MCP tools at `/mcp`, so an agent on any machine needs only a URL and an
API key. The web UI's **Settings → Setup** page shows the exact command for your workspace.

```bash
claude mcp add --transport http enigram http://<host>:8080/mcp \
  --header "Authorization: Bearer <key>"
```

To pin the connection to one workspace:

```bash
claude mcp add --transport http enigram-wb http://<host>:8080/mcp/w/whiteboard \
  --header "Authorization: Bearer <key>"
```

:::note

A missing or wrong key is a 401, which Claude Code reports as an authentication (OAuth) failure:
check the key, not OAuth.

:::

### Over stdio (same machine)

Register the server once. The absolute path matters: `DATA_DIR` and `.env` are resolved from it.

```bash
claude mcp add enigram -- uv --directory /absolute/path/to/enigram run enigram mcp
```

Over stdio there is one workspace (`WORKSPACE`) and no roles, and the memory tools return an
error. The server loads
the index once at startup: after `enigram index`, reconnect it (`/mcp` → enigram → Reconnect).

If long calls time out, start `claude` with a higher `MCP_TOOL_TIMEOUT` (milliseconds).

A tool that refuses says why, then gives a stable code as JSON: see
[Error codes](../reference/errors.md).

## Tools

| Tool | Does | Minimum role |
|---|---|---|
| `query_knowledge_base` | Ask a question | `viewer` |
| `list_documents` | The documents and their indexing status | `viewer` |
| `list_workspaces` | The key's workspaces, its role in each, and the current one | any key |
| `what_changed_since` | Symbols and notes changed since a date or commit | `viewer` |
| `find_symbol` | Where a symbol is defined, with its signature and summary | `viewer` |
| `get_flow` | What an entry point (`GET /users/:id`) does and calls | `viewer` |
| `get_callers` | What calls a symbol directly | `viewer` |
| `query_graph` | The symbols that pass a set of filters | `viewer` |
| `compare_refs` | What changed between two indexed versions | `viewer` |
| `get_annotations` | The notes on one symbol | `viewer` |
| `get_conflicts` | Notes and documents that contradict the code | `viewer` |
| `check_change` | The verified notes a diff would break | `viewer` |
| `search_terms` | Glossary terms matching a word, with where they live | `viewer` |
| `get_term` | One glossary term by name | `viewer` |
| `check_readiness` | Whether the workspace can answer yet, and why not | `viewer` |
| `add_memory`, `search_memory`, `delete_memory` | The agent's own memory (HTTP only) | `contributor` |
| `propose_annotation` | Propose a note for a person to review | `contributor` |

Roles apply over HTTP only; see [Roles and permissions](../reference/roles.md).

### Asking

`query_knowledge_base(question, include_context=false, scope="auto", repo=None)` returns the
answer, `found`, and `sources`. With `include_context=true` it also returns the retrieved text
chunks (large).

- `scope`: `auto` (default, the router picks), `docs`, or `code` (the code agent over the indexed
  repositories).
- `repo=<url>` names a repository and makes `auto` a code question.
- `found` is false when the indexed sources do not answer the question.

Over HTTP every call is stored like a `POST /query`: `GET /queries` shows it with
`source: "mcp"` and the name of the key that asked, and `list_documents` also shows queued
uploads.

### Reading the code graph

`find_symbol(name)`, `get_flow(route)` and `get_callers(symbol)` read the stored graph. They call no
model and spend no tokens, so use them when you know the name or the route, and
`query_knowledge_base` when you have a question.

- Every row has its `file:start-end@sha`, at the indexed commit.
- `repo=<url>` and `ref=<ref>` narrow the search; the default is every indexed repository.
- A result stays under about 40,000 characters. `total` counts every match, and `truncated` is true
  when some are missing.
- `get_callers` lists the calls the index could resolve. Dynamic calls and callers in other
  repositories are not in it, so an empty list is not proof that nothing uses the symbol.

The HTTP API has the same data per repository under `GET /repos/{id}/symbols`.

### Filtering many symbols

`query_graph` lists the symbols that pass every filter you give. It reads the same stored graph, so
it calls no model either. "Every route that touches the table `team_user` and has no verified note"
is one call:

```json
{ "entrypoint": "http_route", "reaches": "team_user", "note": "not_verified" }
```

| Filter | Keeps symbols |
|---|---|
| `kind` | of this kind, such as `function`, `class` or `table` |
| `name`, `file` | whose qualified name or path contains this text; `*` stands for any text |
| `entrypoint` | that an entry point starts in: `any`, or a kind such as `http_route`, `page` or `cron` |
| `route` | whose route contains this text, such as `GET /api/teams` |
| `reaches` | that lead to this symbol |
| `reached_from` | that this symbol leads to |
| `note` | with a `verified` or `needs_verification` note, without a verified one (`not_verified`), or without any (`none`) |

- `reaches` and `reached_from` follow `calls`, `reads_table` and `writes_table`, at most 3 links
  far. `via` picks other links, and `depth` goes up to 6.
- A name that several symbols share is refused with their ids; pass one of those.
- At most 100 symbols come back. `total` counts every match, so narrow the filters when `truncated`
  is true.
- A link the index could not resolve is not followed.

Over HTTP it is `GET /repos/{id}/query`, for one repository.

### Older versions

`find_symbol`, `get_flow`, `get_callers` and `query_graph` take `ref`, the name of an indexed branch
or tag, or of a [snapshot](repositories.md#snapshots-of-older-versions). Without it they read the
repository as indexed now, never a snapshot.

`compare_refs(from_ref, to_ref)` lists the symbols added, removed or changed between two of them, with
their routes; `to_ref` defaults to the current index. It compares the code of each symbol, so one that
only moved within its file is not listed, and one in a renamed file is removed and added. When
`truncated` is true, narrow it with `file`; the three counts always cover everything.

### Workspaces

One connection can use every workspace the key is a member of. A tool call works on:

1. the workspace in its `workspace` argument, else
2. the connection's (`/mcp/w/<workspace>`, or the `X-Enigram-Workspace` header), else
3. the key's default workspace.

Queries, budget, memories and notes all belong to the workspace used. One the key is no member of
answers like one that does not exist.

## Agent memory

Over HTTP three tools let an agent keep its own notes between sessions:

- `add_memory(text)` saves one memory (at most 8000 characters).
- `search_memory(query, limit=5)` returns the memories closest in meaning, best first, each with
  a similarity `score` (1 = same meaning), plus `embed_secs` and `search_secs`.
- `delete_memory(memory_id)` deletes one of its own memories for good; a note proposed from it
  stays.

Memories belong to the API key that added them: another agent key never sees them (without
`ENIGRAM_API_KEYS` everyone shares one set). People do: a `maintainer` or `admin` reads, searches
and deletes every key's memories (the web UI's **Memory** page, or `/memories`), so what agents
remember can be audited; a `contributor` sees and deletes only its own.

Memories are stored in the table `enigram_memories` with the index's embedding model, not in the
knowledge base: `query_knowledge_base` never answers from them and indexing never touches them.
They have no expiry; delete them by hand.

Measure the latency against your Postgres and embedding model (scratch rows, removed after):

```bash
uv run python apps/api/scripts/memory_latency.py --notes 200 --searches 50
```

## Trust metadata: changes, notes, conflicts

With an indexed repository, five tools give an agent trust
metadata, not just text.

### `what_changed_since(since, repo?)`

The symbols added, removed or changed per repository since an ISO date (`2026-10-20`) or an
indexed commit SHA (oldest first, at most 200 per repository), plus the notes flagged, orphaned,
relinked, verified, rejected or marked as conflicting since then. Changes are recorded from the
second index of a repository on; a commit that was never indexed is an error on that repository
(pass a date).

### `get_annotations(symbol, repo?)`

The notes on one symbol with status, reason, conflict flag, verifier and expiry.

### `propose_annotation(target, text?, repo?, ref?, question?, memory_id?, target_kind?, scope?)`

An agent's note, always `proposed`.

- `ref` picks the branch or tag when `repo` is indexed at several.
- `memory_id` promotes one of the caller's own memories (the text defaults to it; another key's
  memory is "not found").
- `question` is kept for the [regression export](#regression-export).
- Without an API key the proposer is `mcp-anonymous`, so a key-less verifier can approve it.

An MCP proposal can be verified or rejected only by a `maintainer`, and never by the key that
proposed it, even as an admin (403). The notes page shows "via MCP by `<key>`", the question and
the memory id.

### `get_conflicts(repo?)`

Notes marked as conflicting with the code, and the stored docs-vs-code contradictions, one item
per document passage (excerpt, entities, and the symbols with `file:start-end@sha` and
probability), plus when detection last ran (`runs` empty = never).

:::caution

The document matches are automatic and often wrong; the tool tells the agent to read the cited
code first.

:::

### `check_change(diff, repo?, ref?)`

Checks a change before it is committed. `diff` is a unified diff against the indexed commit, as
`git diff` prints it. Each indexed symbol the diff touches is rebuilt as the diff leaves it, and
the decision layer reads every `verified` note on that symbol against the new code.

- `violations`: notes the changed code contradicts, with the probability and the reason, and
  notes whose symbol the change removes.
- `uncertain`: notes without a clear verdict.
- `unsure_before`: how many more notes got no clear verdict but were as unclear on the indexed
  code, so the change is not the reason (for example a note on a library's default, which the code
  does not show).
- `skipped`: parts of the diff that were not checked, because no indexed symbol is at those lines
  or the lines differ from the indexed commit (re-index, or diff against the indexed commit).
- `symbols`, `checked`, `not_checked`: the symbols that were mapped, the notes read, and the
  notes over the limit of 20 per call.
- `pii`: the touched SQL columns whose names mark them as personal data (`email`, `password`,
  `customer_id` on a `customers` table, ...), with the category. A warning only: the rules read
  the column and table names (and with `PII_LLM=on` the column types), never values, and miss
  columns with vague names.
- `table_users`: for each SQL table the diff touches (itself or one of its columns, as in a
  migration), the code whose SQL strings read or write it, up to 20 per table.

Nothing is stored. It needs the decision layer and spends query tokens (one decision per note,
a second one when the verdict is not clear).
Over REST it is `POST /check-change`, which a [GitHub Action](pull-requests.md) can run on every pull
request.

:::caution

An empty `violations` is a pass only for the symbols in `symbols`. Notes on callers of a changed
symbol, on entities and on documents are not checked, and the verdicts are a model's.

:::

### `search_terms(query)` and `get_term(name)`

The team's glossary (Knowledge → Glossary): business terms with their meaning, synonyms and the
symbols and documents they live in, verified first. An agent uses it when a question's words do
not appear in the code ("custom properties" may be `saveEventData`). A `proposed` term is an
unchecked draft; `get_term` does not serve rejected ones. The glossary does not change how
`search_code` ranks.

### `check_readiness()`

Says whether the workspace can answer yet, without calling a model. An empty answer is more often
a workspace that is not set up than a question the sources cannot answer, so the server's MCP
instructions ask agents to call it before their first question and when an answer comes back
empty.

- `ready`: false when `blockers` is not empty.
- `blockers`: what makes every answer empty (no repository with symbols and no indexed document).
- `warnings`: what makes some answers weaker or missing: a repository with no symbols, flow
  summaries or code embeddings, a remote with newer commits or a failed remote check, documents
  that failed or are still indexing, the decision layer being off.
- `repos`: per indexed repository its commit, `flows`, `embeddings` and `remote` (`current`,
  `behind`, `unreachable` or `unchecked`). `documents`: the documents by status.

It shows no configuration values.

## Docs-vs-code detection

Detection is a worker job, started by hand (`POST /conflicts/detect` with `{"url", "ref"?}`, or
the CLI below); `GET /conflicts?repo=<id>` and `get_conflicts` only read its stored result.

For every LightRAG entity of the documents indexed from that repository it ranks five candidate
symbols as `search_code` does (full text + code vectors) and asks the
[decision layer](../reference/decision-layer.md) per candidate whether the document contradicts
that code (`doc_code_conflict`, symbol body and callees; stored at p ≥ 0.8).

Files that make no claim about the code are skipped: agent instructions (`CLAUDE.md`,
`AGENTS.md`, `.claude/`, `.cursor/`), changelogs, codes of conduct and GitHub templates. A dry
run (`--entity`) also asks whether entity and symbol are the same thing (`entity_symbol_same`,
shown as `link p`, not a gate).

:::warning[Cost]

That is about five calls per entity: run it with Jev (`DECISION_PROVIDER=jev`). On the chat-model
fallback it costs thousands of LLM calls and `MAX_TOKENS_PER_JOB` stops it as `budget_exceeded`.

:::

```bash
# dry run on a few entities: prints each candidate's link p and conflict p; stores nothing
uv run enigram conflicts detect --url https://github.com/org/app --ref v1 --entity "Some Entity"
# full run: replaces the repository's stored links and conflicts
uv run enigram conflicts detect --url https://github.com/org/app --ref v1
```

## Regression export

Approved MCP proposals that carry a question become regression cases (not the golden set):

```bash
uv run enigram regression export [--out eval/regression.yaml]
```
