"""Audit a tagged submission and report the result on its pull request.

A tag is the entrant saying "this is my submission". Two things can then be
checked that a static diff cannot:

1. the repository's own tooling runs against the tagged tree, in a real
   checkout, without a human supplying files by hand;
2. the tag commit is tied to the PR that delivered it, so the verdict lands
   where the entrant can read it.

GitHub cannot call this deployment, so tags are discovered by polling on the
cron schedule rather than by a tag webhook.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
from pathlib import Path

COMMENT_MARKER = "<!-- benchmark-tag-audit -->"
TOOL_TIMEOUT = 180

# Tooling shipped by the benchmark repo itself, run in the tagged checkout.
TOOL_COMMANDS = [
    ("unit tests", "{py} -m unittest discover -s chat-simple/audit -t chat-simple/audit"),
]
SCORE_COMMAND = "{py} chat-simple/audit/scorecard.py --src {src} --prompt {prompt} --json {out}"


def _py() -> str:
    return sys.executable or "python3"


class Tag:
    def __init__(self, name: str, sha: str, commit_sha: str):
        self.name = name
        self.sha = sha
        self.commit_sha = commit_sha


def list_tags(gh) -> list[Tag]:
    """Annotated and lightweight tags both resolve to the commit they point at."""
    tags = []
    for raw in gh.pages(f"/repos/{gh.repo}/tags"):
        commit = (raw.get("commit") or {}).get("sha", "")
        if commit:
            tags.append(Tag(raw["name"], raw["sha"], commit))
    return tags


def pr_for_commit(gh, sha: str) -> int | None:
    """Open PR whose head is this commit, or None if the tag is on the base/untracked."""
    try:
        pulls = gh.json(f"/repos/{gh.repo}/commits/{sha}/pulls") or []
    except urllib.error.HTTPError:
        return None
    for pull in pulls:
        if pull.get("state") == "open":
            return pull["number"]
    return None


def _remote_url(repo: str, token: str) -> str:
    """A local path is used as-is, so the auditor can be exercised without network."""
    if repo.startswith(("/", ".", "file:")) or os.path.isdir(repo):
        return repo
    if not token:
        return f"https://github.com/{repo}.git"
    return f"https://x-access-token:{urllib.parse.quote(token)}@github.com/{repo}.git"


def clone_at(repo: str, token: str, sha: str, dest: Path) -> Path:
    """Fetch one commit without history. Errors never carry the token."""
    url = _remote_url(repo, token)
    work = dest / "src"
    for args in (
        ["git", "init", "-q", str(work)],
        ["git", "-C", str(work), "remote", "add", "origin", url],
        ["git", "-c", "http.version=HTTP/1.1", "-C", str(work),
         "fetch", "-q", "--depth", "1", "origin", sha],
        ["git", "-C", str(work), "checkout", "-q", "FETCH_HEAD"],
    ):
        proc = subprocess.run(args, capture_output=True, text=True, timeout=TOOL_TIMEOUT)
        if proc.returncode != 0:
            raise RuntimeError(_scrub(f"git failed: {proc.stderr.strip()}", token))
    return work


def _scrub(message: str, token: str) -> str:
    return message.replace(token, "***") if token else message


def run_tool(cmd: str, cwd: Path) -> dict:
    proc = subprocess.run(cmd, shell=True, cwd=str(cwd), capture_output=True,
                          text=True, timeout=TOOL_TIMEOUT)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    return {
        "cmd": cmd,
        "ok": proc.returncode == 0,
        "exit": proc.returncode,
        "detail": "\n".join(tail[-6:]),
    }


def detect_runs(work: Path) -> list[str]:
    root = work / "results"
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def score_runs(work: Path, tmp: Path, prompt: str | None) -> list[dict]:
    if not detect_runs(work):
        return []
    if not (work / "chat-simple/audit/scorecard.py").exists():
        return [{"run": None, "ok": False,
                 "detail": ["chat-simple/audit/scorecard.py is absent from the tagged tree",
                            "the tag must be cut from a commit that contains the audit tooling"]}]
    tmp.mkdir(parents=True, exist_ok=True)
    scored = []
    for name in detect_runs(work):
        out = tmp / f"{name}.json"
        cmd = SCORE_COMMAND.format(py=_py(), src=f"results/{name}",
                                   prompt=prompt or "prompts/chat-simple/prompt.txt",
                                   out=str(out))
        proc = subprocess.run(cmd, shell=True, cwd=str(work), capture_output=True,
                              text=True, timeout=TOOL_TIMEOUT)
        entry = {"run": name, "ok": proc.returncode == 0}
        if out.exists():
            try:
                data = json.loads(out.read_text())
                entry["score"] = data.get("score")
                entry["bench"] = data.get("bench")
                entry["identification"] = (data.get("identification") or {}).get("evidence")
            except (ValueError, OSError):
                entry["ok"] = False
        if not entry["ok"]:
            entry["detail"] = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
        scored.append(entry)
    return scored


def audit_tag(gh, tag: Tag, tmp: Path, prompt: str | None = None) -> dict:
    work = clone_at(gh.repo, gh.token, tag.commit_sha, tmp)
    report = {
        "tag": tag.name,
        "commit": tag.commit_sha[:7],
        "pr": pr_for_commit(gh, tag.commit_sha),
        "checks": [run_tool(c.format(py=_py()), work) for c, _ in TOOL_COMMANDS],
        "scores": score_runs(work, tmp, prompt),
    }
    report["ok"] = all(c["ok"] for c in report["checks"])
    return report


def render(report: dict) -> str:
    verdict = "✅ tooling passed" if report["ok"] else "❌ tooling failed"
    lines = [
        COMMENT_MARKER,
        f"### Tagged submission `{report['tag']}` @ `{report['commit']}`",
        "",
        f"**{verdict}** in a clean checkout of the tag.",
        "",
        "| check | result |",
        "|---|---|",
    ]
    for check in report["checks"]:
        lines.append(f"| `{check['cmd']}` | {'✅' if check['ok'] else '❌'} |")
    if report["scores"]:
        lines += ["", "| run | score | bench |", "|---|---:|---|"]
        for score in report["scores"]:
            if not score.get("run"):
                lines += ["", f"> {score['detail'][0]}. {score['detail'][1]}.", ""]
                continue
            if score.get("ok"):
                lines.append(f"| `{score['run']}` | {score['score']} | {score.get('bench')} |")
            else:
                lines.append(f"| `{score['run']}` | not scored | — |")
    else:
        lines += ["", "No `results/<run>/` directory in the tagged tree."]
    failed = [c for c in report["checks"] if not c["ok"]]
    if failed:
        lines += ["", "<details><summary>Failure output</summary>", "", "```"]
        lines += [f"$ {c['cmd']}\n{c['detail']}" for c in failed]
        lines += ["```", "", "</details>"]
    lines += ["", "<sub>Tag audit: a clean checkout of the exact commit, "
              "run with the repository's own tooling.</sub>"]
    return "\n".join(lines)


def run(config: dict, gh, kv_get, kv_set) -> int:
    """Poll tags; audit each once and comment on the PR that delivered it."""
    limit = int(config.get("tag_limit", 5))
    post = bool(config.get("post_comments", False))
    prompt = config.get("prompt_path")

    tags = list_tags(gh)[:limit]
    if not tags:
        print(f"{gh.repo}: no tags yet, nothing to audit")
        return 0

    audited = 0
    for tag in tags:
        key = f"tag/{tag.name}/{tag.commit_sha[:12]}"
        if kv_get(key) == "done":
            print(f"{tag.name}: already audited at {tag.commit_sha[:7]}, skipping")
            continue
        number = pr_for_commit(gh, tag.commit_sha)
        if number is None:
            print(f"{tag.name}: commit {tag.commit_sha[:7]} is not the head of an open PR, skipping")
            continue
        tmp = Path(tempfile.mkdtemp(prefix="tag-audit-"))
        try:
            report = audit_tag(gh, tag, tmp, prompt)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print(render(report))
        if post:
            gh.upsert_comment(number, render(report), marker=COMMENT_MARKER)
        kv_set(key, "done")
        audited += 1
    print(f"audited {audited} tag(s)")
    return 0
