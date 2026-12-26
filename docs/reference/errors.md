---
title: Error codes
description: The stable codes Enigram sends with a refusal, over HTTP and MCP.
---

# Error codes

A refusal carries a sentence for people and a `code` for programs. Branch on the code, not on the
sentence: the sentence may be reworded, while a published code keeps its meaning. New codes can
appear, so treat one you do not know as `failed`.

| Code | Means |
|---|---|
| `workspace_not_found` | No such workspace, or you are no member of it (the two look the same) |
| `role_too_low` | Your role in the workspace is below the one this needs |
| `not_allowed` | You may not do this to this item, such as changing another person's note |
| `not_found` | The item named does not exist |
| `repo_not_indexed` | The repository, or that ref of it, is not indexed in this workspace |
| `invalid_argument` | An argument is outside what this accepts; the message says what it accepts |
| `budget_exceeded` | A daily or per-key token cap is used up |
| `provider_unavailable` | A model provider cannot be reached, refuses the key, or lacks the model |
| `not_configured` | The server runs without the part this needs; asking again does not help |
| `failed` | Anything else: read the message |

## Over HTTP

```json
{
  "detail": "No workspace 'nope'",
  "code": "workspace_not_found",
  "fix": "Use one of your workspaces: GET /workspaces, or the MCP tool list_workspaces."
}
```

`fix` is one sentence on what to do, or null. The status code says the kind of failure as before.

Some errors have only `detail`: a missing or invalid API key (401), a request that does not match
the schema (422, where `detail` is a list), and simple checks of a route, such as an unknown job id
or a repository that is already queued. An `error` in a chat's event stream is text only too.

## Over MCP

The result has `isError: true` and two text blocks: the message, then `{"code", "fix"}` as JSON.
Arguments that do not match a tool's schema, and an unknown tool, give the message alone.
