"""Cron automation: audit open PRs on the benchmark archive and report verdicts.

No LLM. Reads the install config, fetches each open PR plus the text files it
touches from the GitHub REST API, runs the pure rules in audit_rules, and
optionally posts one comment per PR (idempotent via the KV store, so a daily
cron does not spam a PR it already reviewed at the same head SHA).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from audit_rules import PullRequest, audit
from scorecard import evaluate

import tag_audit

GITHUB_API = "https://api.github.com"
MAX_TEXT_FILE_BYTES = 200_000
TEXT_SUFFIXES = (".md", ".txt", ".json", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
                 ".css", ".html", ".svg", ".yml", ".yaml", ".toml", ".sh", ".py", ".go")
COMMENT_MARKER = "<!-- benchmark-pr-audit -->"

_KV_TOKEN = os.environ.get("AUTOMATION_KV_TOKEN", "")
_KV_BASE = os.environ.get("AUTOMATION_API_URL", "").rstrip("/")


# ---------------------------------------------------------------- infrastructure

def load_config() -> dict:
    path = os.environ.get("AUTOMATION_CONFIG_PATH", "")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def get_secret(name: str) -> str:
    """Prefer an injected env var, else the local agent server, else the Cloud API."""
    if os.environ.get(name):
        return os.environ[name]
    url = os.environ.get("AGENT_SERVER_URL", "").rstrip("/")
    key = os.environ.get("SESSION_API_KEY") or os.environ.get("OH_SESSION_API_KEYS_0", "")
    if url:
        url = f"{url}/api/settings/secrets/{name}"
    else:
        api = os.environ["OPENHANDS_CLOUD_API_URL"].rstrip("/")
        url = f"{api}/api/v1/sandboxes/{os.environ['SANDBOX_ID']}/settings/secrets/{name}"
    req = urllib.request.Request(url, headers={"X-Session-API-Key": key})
    with urllib.request.urlopen(req) as resp:
        return resp.read().decode().strip()


def fire_callback(status: str = "COMPLETED", error: str | None = None) -> None:
    url = os.environ.get("AUTOMATION_CALLBACK_URL", "")
    if not url:
        return
    body = {"status": status, "run_id": os.environ.get("AUTOMATION_RUN_ID", "")}
    if error:
        body["error"] = error
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {os.environ.get('AUTOMATION_CALLBACK_API_KEY', '')}"})
    try:
        urllib.request.urlopen(req)
    except Exception as exc:  # callback must never mask the real result
        print(f"Callback error: {exc}")


def kv_available() -> bool:
    return bool(_KV_TOKEN and _KV_BASE)


def kv_get(key: str):
    if not kv_available():
        return None
    req = urllib.request.Request(f"{_KV_BASE}/v1/kv/{key}",
                                 headers={"Authorization": f"Bearer {_KV_TOKEN}"})
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())["value"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def kv_set(key: str, value) -> None:
    if not kv_available():
        return
    req = urllib.request.Request(
        f"{_KV_BASE}/v1/kv/{key}", data=json.dumps(value).encode(), method="PUT",
        headers={"Authorization": f"Bearer {_KV_TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        resp.read()


# ---------------------------------------------------------------- github access

class GitHub:
    def __init__(self, token: str, repo: str):
        self.token = token
        self.repo = repo

    def _request(self, path: str, accept: str = "application/vnd.github+json",
                 method: str = "GET", payload: dict | None = None) -> bytes:
        url = path if path.startswith("http") else f"{GITHUB_API}{path}"
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {
            "Accept": accept,
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "benchmark-pr-auditor",
        }
        if data:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()

    def json(self, path: str):
        return json.loads(self._request(f"{GITHUB_API}{path}") or b"null")

    def pages(self, path: str) -> list:
        items, page = [], 1
        sep = "&" if "?" in path else "?"
        while True:
            chunk = self.json(f"{path}{sep}per_page=100&page={page}") or []
            items.extend(chunk)
            if len(chunk) < 100:
                return items
            page += 1

    def text(self, path: str, ref: str) -> str:
        if not path.endswith(TEXT_SUFFIXES):
            return ""
        quoted = urllib.parse.quote(path)
        try:
            raw = self._request(
                f"{GITHUB_API}/repos/{self.repo}/contents/{quoted}?ref={urllib.parse.quote(ref)}",
                accept="application/vnd.github.raw")
        except (urllib.error.HTTPError, OSError):
            return ""
        if len(raw) > MAX_TEXT_FILE_BYTES:
            return ""
        return raw.decode("utf-8", "replace")

    def open_prs(self) -> list[int]:
        return [p["number"] for p in self.pages(f"/repos/{self.repo}/pulls?state=open")]

    def pr(self, number: int) -> dict:
        meta = self.json(f"/repos/{self.repo}/pulls/{number}")
        return {
            "number": meta["number"],
            "title": meta["title"],
            "body": meta.get("body") or "",
            "headRefName": meta["head"]["ref"],
            "baseRefName": meta["base"]["ref"],
            "headSha": meta["head"]["sha"],
            "files": self.pages(f"/repos/{self.repo}/pulls/{number}/files"),
        }

    def base_paths(self, branch: str) -> set[str]:
        try:
            tree = self.json(
                f"/repos/{self.repo}/git/trees/{urllib.parse.quote(branch)}?recursive=1")
        except urllib.error.HTTPError:
            return set()
        return {t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"}

    def upsert_comment(self, number: int, body: str, marker: str = COMMENT_MARKER) -> str:
        """Create or refresh this automation's single comment on the PR."""
        comments = self.pages(f"/repos/{self.repo}/issues/{number}/comments")
        existing = next((c for c in comments if marker in (c.get("body") or "")), None)
        if existing:
            self._request(f"{GITHUB_API}/repos/{self.repo}/issues/comments/{existing['id']}",
                          method="PATCH", payload={"body": body})
            return "updated"
        self._request(f"{GITHUB_API}/repos/{self.repo}/issues/{number}/comments",
                      method="POST", payload={"body": body})
        return "created"


# ---------------------------------------------------------------- scoring

def score_run(raw: dict, gh: GitHub) -> list[dict]:
    """Score each result dir with the judge for the benchmark it qualifies for."""
    import tempfile
    from pathlib import Path

    scored = []
    result_prefix = "results/"
    dirs = sorted({f["filename"].split("/")[1] for f in raw.get("files", [])
                   if f["filename"].startswith(result_prefix)
                   and f["filename"].count("/") >= 2})
    for name in dirs:
        prefix = f"{result_prefix}{name}/"
        with tempfile.TemporaryDirectory() as tmp:
            for f in raw.get("files", []):
                if not f["filename"].startswith(prefix):
                    continue
                rel = f["filename"][len(prefix):]
                body = gh.text(f["filename"], raw["headRefName"])
                if not body:
                    continue
                dest = Path(tmp) / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(body, encoding="utf-8")
            report = evaluate(Path(tmp))
        report["result_dir"] = name
        scored.append(report)
    return scored


def to_pull_request(raw: dict, gh: GitHub, seen_on_base: set[str]) -> PullRequest:
    ref = raw["headRefName"]
    files = [{"filename": f["filename"], "status": f.get("status", "modified"),
              "additions": f.get("additions", 0), "deletions": f.get("deletions", 0)}
             for f in raw.get("files", [])]
    contents = {}
    for f in files:
        text = gh.text(f["filename"], ref)
        if text:
            contents[f["filename"]] = text
    return PullRequest(
        number=raw["number"], title=raw["title"], body=raw.get("body") or "",
        files=files, head_ref=ref, base_ref=raw["baseRefName"],
        contents=contents, existing_on_base=seen_on_base,
        readme_text=gh.text("README.md", ref),
    )


def render_comment(report: dict) -> str:
    icon = {"pass": "✅", "fail": "❌", "na": "➖"}
    blocking = [f for f in report["findings"] if f["severity"] == "P1" and f["status"] == "fail"]
    lines = [
        COMMENT_MARKER,
        "_This comment was created by an AI agent (OpenHands) on behalf of the repository owner._",
        "",
        f"### Benchmark record audit — **{report['verdict']}**",
        "",
        (f"{len(blocking)} blocking finding(s); this PR is not a valid benchmark record yet."
         if blocking else "No blocking findings."),
        "",
        "| | id | check | result |",
        "|---|---|---|---|",
    ]
    for f in report["findings"]:
        lines.append(f"| {icon[f['status']]} | {f['id']} | {f['title']} | {f['status']} |")
    details = [f for f in report["findings"] if f["status"] == "fail" and f["evidence"]]
    if details:
        lines += ["", "<details><summary>Evidence</summary>", ""]
        for f in details:
            lines.append(f"**{f['id']} — {f['title']}**")
            lines += [f"- `{e}`" for e in f["evidence"][:10]]
            lines.append("")
        lines.append("</details>")
    for sc in report.get("scores", []):
        lines += ["", f"#### `{sc['result_dir']}` — {sc['score']}/100", "",
                  "| tier | category | pts |", "|---|---|---|"]
        for cat in sc["categories"]:
            lines.append(f"| T{cat['tier']} | {cat['name']} "
                         f"| {cat['points']}/{cat['weight']} |")
        lost = [c for c in sc["categories"] if c["points"] < c["weight"]]
        if lost:
            lines += ["", "Not credited: " + ", ".join(f"**{c['name']}**" for c in lost)]
    lines += ["", "Criteria: `CRITERIA.md`; scoring: `RUBRIC.md`."]
    return "\n".join(lines)


def render_console(reports: list[dict]) -> str:
    out = []
    for report in reports:
        out.append(f"PR #{report['pr']}  [{report['verdict']}]  {report['title']}")
        for sc in report.get("scores", []):
            out.append(f"  SCORE {sc['score']}/100  ({sc['result_dir']})")
        for f in report["findings"]:
            out.append(f"  {f['status'].upper():4}  {f['id']} ({f['severity']}) {f['title']}")
            for e in f["evidence"][:4]:
                out.append(f"          - {e}")
    return "\n".join(out)


# ---------------------------------------------------------------- main

def run() -> int:
    config = load_config()
    repo = config.get("repository", "James-Burgess/benchmark")
    post = bool(config.get("post_comments", False))

    token = get_secret(config.get("github_token_secret", "GITHUB_PERSONAL_ACCESS_TOKEN"))
    gh = GitHub(token, repo)

    if config.get("mode") == "tags":
        return tag_audit.run(config, gh, kv_get, kv_set)

    numbers = gh.open_prs()
    if not numbers:
        print(f"{repo}: no open pull requests")
        return 0

    seen_on_base = gh.base_paths("master")
    reports = []
    for number in numbers:
        raw = gh.pr(number)
        report = audit(to_pull_request(raw, gh, seen_on_base))
        report["head_sha"] = raw["headSha"]
        report["scores"] = score_run(raw, gh)
        reports.append(report)

        if post:
            state_key = f"audited/{number}"
            if kv_get(state_key) == raw["headSha"]:
                print(f"PR #{number}: already audited at {raw['headSha'][:7]}, skipping comment")
            else:
                action = gh.upsert_comment(number, render_comment(report))
                print(f"PR #{number}: comment {action}")
                kv_set(state_key, raw["headSha"])

    print(render_console(reports))
    return 0


def main() -> int:
    failed = False
    try:
        run()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        fire_callback("FAILED", str(exc))
        failed = True
    if not failed:
        fire_callback("COMPLETED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
