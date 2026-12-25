# smoke

Opens Chat of a running stack in a real browser, asks one question, waits for the answer and
checks that it cites code (`path:line@sha`) and that a click on a citation opens that line. Exit code 0 when it does, 1 with the reason on stderr
when it does not. It is not part of CI.

It needs:

- the stack running (`make up`) with `BLOB_URL` set, or the overlay with a local bucket
  ([deployment](../../docs/self-hosting/deployment.md#run-the-api-without-a-shared-disk));
- an LLM key in `.env`: **each run asks one question and spends its tokens**;
- a repository indexed in the workspace, and a question its code answers. The default question is
  about [umami](https://github.com/ranggaaprilio/umami) (`eval/golden-umami.yaml`);
- Microsoft Edge, or another browser with `SMOKE_CHANNEL` (`chrome`).

```bash
npm ci
npm run chat                                          # the web UI has ENIGRAM_WEB_KEY
SMOKE_USER=alice SMOKE_PASSWORD=alice npm run chat    # sign-in with the local Keycloak
```

| Variable | Default |
|---|---|
| `SMOKE_URL` | `http://localhost:3000` |
| `SMOKE_WORKSPACE` | `default` |
| `SMOKE_QUESTION` | what umami's tracking endpoint answers for an unknown website |
| `SMOKE_USER`, `SMOKE_PASSWORD` | none; needed when the UI asks to sign in |
| `SMOKE_CHANNEL` | `msedge` |

Every run leaves its chat in the user's list; delete it there. The first question after the API
container is made is slower, because the API clones the repository first.
