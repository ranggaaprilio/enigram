"""The GitHub Action's script: sends a pull request's diff to Enigram (POST /check-change) and
reports the verified notes it breaks as warnings and in the job summary. Standard library only."""

import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

PART_CHARS = 200_000  # the API's limit for one diff
TIMEOUT_SECS = 300  # one model decision per note, up to 20 per part


class CheckFailed(Exception):
    """The check could not run; the message says why."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take the key along to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


def command(kind: str, message: str, file: str = "") -> None:
    """A workflow command; its data is escaped, so a note's text cannot start another one."""

    def escape(text: str) -> str:
        return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    where = " file=" + escape(file).replace(":", "%3A").replace(",", "%2C") if file else ""
    print(f"::{kind}{where}::{escape(message)}")


def pull_request_diff(base: str, head: str) -> str:
    """What the pull request changes since it left its base. Renames are detected: a moved file
    must not look like a removed one. `--text`: a .gitattributes in the pull request must not
    hide a file as binary. Decoded without newline translation, which would shift the hunks."""
    git = ["git", "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--text"]
    done = subprocess.run(
        [*git, "--no-textconv", "--find-renames", f"{base}...{head}"], capture_output=True
    )
    if done.returncode:
        raise CheckFailed(
            f"git diff failed: {done.stderr.decode(errors='replace').strip()[:300]} "
            "(does actions/checkout have fetch-depth: 0?)"
        )
    return done.stdout.decode(errors="replace")


def parts(diff: str) -> tuple[list[str], list[str]]:
    """The diff in parts the API accepts, cut between files (a large file between its hunks), and
    the files with a hunk too large for one. New files and files without hunks (only renamed)
    hold no code that a note is on."""
    out: list[str] = []
    too_large: list[str] = []
    for file in re.split(r"^(?=diff --git )", diff, flags=re.MULTILINE):
        header, *hunks = re.split(r"^(?=@@ )", file, flags=re.MULTILINE)
        if not hunks or "\n--- /dev/null\n" in header:
            continue
        fitting = [h for h in hunks if len(header) + len(h) <= PART_CHARS]
        if len(fitting) < len(hunks):
            too_large.append(header.split("\n")[0].removeprefix("diff --git "))
        pieces = [file] if len(file) <= PART_CHARS else [header + h for h in fitting]
        for piece in pieces:
            if out and len(out[-1]) + len(piece) <= PART_CHARS:
                out[-1] += piece
            else:
                out.append(piece)
    return out, too_large


def ask(diff: str) -> dict:
    env = os.environ
    headers = {"Authorization": f"Bearer {env['ENIGRAM_KEY']}", "Content-Type": "application/json"}
    if env.get("ENIGRAM_WORKSPACE"):
        headers["X-Enigram-Workspace"] = env["ENIGRAM_WORKSPACE"]
    body = {"diff": diff, "repo": env["ENIGRAM_REPO"], "ref": env.get("ENIGRAM_REF") or None}
    url = env["ENIGRAM_URL"].rstrip("/") + "/check-change"
    if not url.startswith(("https://", "http://")):
        raise CheckFailed("url must start with https:// or http://")
    request = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT_SECS) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e)
            why = " ".join(str(said[k]) for k in ("detail", "fix") if said.get(k))
        except (ValueError, AttributeError):
            why = ""
        raise CheckFailed(f"Enigram answered {e.code}. {why}".strip()) from e
    except (OSError, ValueError) as e:  # URLError and timeouts are OSErrors
        raise CheckFailed(f"Enigram did not answer: {e}") from e


def summary(found: dict[str, list], checked: int, not_checked: int, too_large: list[str]) -> str:
    def text(value: object) -> str:
        return html.escape(" ".join(str(value).split()))

    def notes(title: str, hits: list[dict]) -> list[str]:
        if not hits:
            return []
        out = [f"### {title}", ""]
        for h in hits:
            out.append(f"- **note#{h['note_id']}** on <code>{text(h['symbol'])}</code>")
            out.append(f"  <br>{text(h['text'])}")
            if h.get("reason"):
                out.append(f"  <br><em>{text(h['reason'])}</em>")
        return [*out, ""]

    lines = ["## Enigram change check", ""]
    lines += notes("Notes this change breaks", found["violations"])
    lines += notes("No clear verdict: read these yourself", found["uncertain"])
    if not found["violations"] and not found["uncertain"]:
        lines += ["No verified note is broken by the parts that were checked.", ""]
    lines.append(
        f"{len(found['symbols'])} indexed symbols touched, {checked} notes read by a model."
    )
    if not_checked:
        lines.append(f"{not_checked} more notes were over the limit and not read.")
    if found["skipped"]:
        lines.append(
            f"{len(found['skipped'])} places were not checked: no indexed symbol there, or the "
            "code differs from the indexed commit."
        )
    lines += [f"Too large to check: <code>{text(f)}</code>" for f in too_large]
    return "\n".join(lines) + "\n"


def main() -> int:
    env = os.environ
    strict = env.get("FAIL_ON_VIOLATION", "").lower() == "true"
    if not env.get("BASE_SHA") or not env.get("HEAD_SHA"):
        command("notice", "Enigram: not a pull request, nothing to check.")
        return 0
    if not env.get("ENIGRAM_KEY"):
        # Secrets are not given to pull requests from forks.
        command("notice", "Enigram: no API key, so this pull request was not checked.")
        return 0
    found: dict[str, list] = {"symbols": [], "violations": [], "uncertain": [], "skipped": []}
    checked = not_checked = 0
    try:
        sent, too_large = parts(pull_request_diff(env["BASE_SHA"], env["HEAD_SHA"]))
        for part in sent:
            answer = ask(part)
            for name, rows in found.items():
                rows += answer[name]
            checked += answer["checked"]
            not_checked += answer["not_checked"]
    except CheckFailed as e:
        command("error" if strict else "warning", f"Enigram could not check this change: {e}")
        return int(strict)
    for hit in found["violations"]:
        message = f"Breaks note#{hit['note_id']}: {hit['text']}"
        if hit.get("reason"):
            message += f"\n{hit['reason']}"
        command("error" if strict else "warning", message, hit["symbol"].split("#")[0])
    for hit in found["uncertain"]:
        message = f"May touch note#{hit['note_id']}, read it: {hit['text']}"
        command("notice", message, hit["symbol"].split("#")[0])
    missed = [f"{name}: too large to check" for name in too_large]
    if not_checked:
        missed.append(f"{not_checked} notes were over the limit of one request")
    for what in missed:
        command("error" if strict else "warning", f"Enigram did not check everything. {what}")
    if drifted := sum(1 for s in found["skipped"] if s["symbol"]):
        command(
            "warning",
            f"Enigram did not check {drifted} changed symbols: their code differs from the "
            "indexed commit. Index the base branch again.",
        )
    report = summary(found, checked, not_checked, too_large)
    if path := env.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(report)
    print(f"{len(found['violations'])} violations, {len(found['uncertain'])} without a verdict")
    return int(strict and bool(found["violations"] or missed))


if __name__ == "__main__":
    sys.exit(main())
