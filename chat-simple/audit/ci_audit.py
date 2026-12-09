"""GitHub Actions CI entrypoint for auditing benchmark PRs without an LLM.

Runs directly on the checked-out PR workspace:
1. Builds a ``PullRequest`` from ``git diff`` against the base ref plus the
   GitHub event payload (zero extra GitHub API reads for file contents).
2. Evaluates PR hygiene rules (``audit_rules.py``: B1-B6 blocking, A1-A6 advisory).
3. Scores every touched ``results/<run>/`` directory with ``scorecard.py``.
4. Optionally runs the live mock-Ollama smoke gate (``smoke.py``) — installing
   declared npm dependencies when absent and capturing desktop/mobile screenshots.
5. Writes a Markdown summary to ``GITHUB_STEP_SUMMARY`` and (when ``GITHUB_TOKEN``
   and ``--post-comment`` are set) upserts a single sticky PR comment.
6. Optionally posts a structured ``@openhands`` dispatch comment for Stage 2
   tasks (``auth-test`` or ``deep-review``).

Usage (local dry-run):
    python3 chat-simple/audit/ci_audit.py --base origin/master --title "my pr" --no-smoke

Usage (GitHub Actions):
    python3 chat-simple/audit/ci_audit.py --post-comment --screenshots-dir /tmp/shots
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from audit_rules import PullRequest, audit
from main import COMMENT_MARKER, GitHub
from scorecard import evaluate
from smoke import run_smoke

MAX_TEXT_BYTES = 200_000
TEXT_SUFFIXES = (
    ".md", ".txt", ".json", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".css", ".html", ".svg", ".yml", ".yaml", ".toml", ".sh", ".py", ".go",
)
STATUS_MAP = {"A": "added", "M": "modified", "D": "removed", "R": "renamed", "C": "copied"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, errors="replace")


def collect_pr_from_git(
    repo: Path,
    base_ref: str,
    head_ref: str = "HEAD",
    number: int = 0,
    title: str = "",
    body: str = "",
) -> PullRequest:
    """Build a PullRequest object directly from the checked-out git repository."""
    merge_base = _git(repo, "merge-base", base_ref, head_ref).strip()
    name_status = _git(repo, "diff", "--name-status", f"{merge_base}..{head_ref}").splitlines()
    numstat_raw = _git(repo, "diff", "--numstat", f"{merge_base}..{head_ref}").splitlines()

    stats: dict[str, tuple[int, int]] = {}
    for line in numstat_raw:
        parts = line.split("\t")
        if len(parts) >= 3:
            add = int(parts[0]) if parts[0].isdigit() else 0
            rem = int(parts[1]) if parts[1].isdigit() else 0
            stats[parts[-1]] = (add, rem)

    files: list[dict] = []
    contents: dict[str, str] = {}
    for line in name_status:
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        code = parts[0][:1]
        filename = parts[-1]
        status = STATUS_MAP.get(code, "modified")
        add, rem = stats.get(filename, (0, 0))
        files.append({"filename": filename, "status": status, "additions": add, "deletions": rem})
        if status != "removed" and filename.endswith(TEXT_SUFFIXES):
            p = repo / filename
            if p.is_file() and p.stat().st_size <= MAX_TEXT_BYTES:
                contents[filename] = p.read_text("utf-8", "replace")

    existing_on_base = set(_git(repo, "ls-tree", "-r", "--name-only", base_ref).splitlines())
    readme_path = repo / "README.md"
    readme_text = readme_path.read_text("utf-8", "replace") if readme_path.is_file() else ""

    return PullRequest(
        number=number,
        title=title,
        body=body,
        files=files,
        head_ref=head_ref,
        base_ref=base_ref,
        contents=contents,
        existing_on_base=existing_on_base,
        readme_text=readme_text,
    )


def maybe_prepare_app_deps(app_dir: Path) -> None:
    """Install npm dependencies if package.json declares them and node_modules is absent."""
    pkg_path = app_dir / "package.json"
    if not pkg_path.is_file() or (app_dir / "node_modules").exists():
        return
    try:
        pkg = json.loads(pkg_path.read_text("utf-8", "replace"))
    except json.JSONDecodeError:
        return
    deps = (pkg.get("dependencies") or {}) | (pkg.get("devDependencies") or {})
    if not deps:
        return
    cmd = ["npm", "ci", "--no-audit", "--no-fund"] if (app_dir / "package-lock.json").is_file() else [
        "npm", "install", "--no-audit", "--no-fund"
    ]
    subprocess.run(cmd, cwd=str(app_dir), check=False, timeout=120)
    # Build production bundle if package.json has a build script and dist/ is missing
    scripts = pkg.get("scripts") or {}
    if scripts.get("build") and not (app_dir / "dist").exists():
        subprocess.run(["npm", "run", "build"], cwd=str(app_dir), check=False, timeout=120)


def score_touched_runs(
    repo: Path,
    result_dirs: set[str],
    run_live_smoke: bool = True,
    screenshots_root: Path | None = None,
) -> list[dict]:
    prompt_simple = repo / "prompts" / "chat-simple" / "prompt.txt"
    scored = []
    for name in sorted(result_dirs):
        app_dir = repo / "results" / name
        if not app_dir.is_dir():
            continue
        sm = None
        if run_live_smoke:
            maybe_prepare_app_deps(app_dir)
            shots = (screenshots_root / name) if screenshots_root else None
            sm = run_smoke(app_dir, screenshots_dir=shots, boot_timeout=15.0)
            sm["source"] = f"results/{name}"
        report = evaluate(app_dir, prompt_simple if prompt_simple.is_file() else None, smoke=sm)
        report["source"] = f"results/{name}"
        report["result_dir"] = name
        scored.append(report)
    return scored


def render_ci_comment(report: dict, mention: str = "@openhands") -> str:
    icon = {"pass": "✅", "fail": "❌", "na": "➖"}
    blocking = [f for f in report["findings"] if f["severity"] == "P1" and f["status"] == "fail"]
    lines = [
        COMMENT_MARKER,
        f"### Benchmark CI Audit — **{report['verdict']}**",
        "",
        (f"{len(blocking)} blocking finding(s); this PR is not a valid benchmark record yet."
         if blocking else "No blocking hygiene findings."),
        "",
        "| | id | check | result |",
        "|---|---|---|---|",
    ]
    for f in report["findings"]:
        lines.append(f"| {icon[f['status']]} | {f['id']} | {f['title']} | {f['status']} |")

    details = [f for f in report["findings"] if f["status"] == "fail" and f["evidence"]]
    if details:
        lines += ["", "<details><summary>Hygiene evidence</summary>", ""]
        for f in details:
            lines.append(f"**{f['id']} — {f['title']}**")
            lines += [f"- `{e}`" for e in f["evidence"][:10]]
            lines.append("")
        lines.append("</details>")

    for sc in report.get("scores", []):
        score_hdr = f"#### `{sc['result_dir']}` — **{sc['score']}/100**"
        if sc.get("gate_failed"):
            score_hdr += f" *(capped from {sc['raw_score']} — runtime gate failed: {sc['gate_failed']})*"
        lines += ["", score_hdr, "", "| tier | category | pts |", "|---|---|---:|"]
        for cat in sc["categories"]:
            lines.append(f"| T{cat['tier']} | {cat['name']} | {cat['points']}/{cat['weight']} |")

        m = sc.get("metrics") or {}
        if m:
            biggest = (
                f"`{m['largest_js_ts_file']}` ({m['largest_js_ts_loc']}L, {m['largest_js_ts_share_pct']}%)"
                if m.get("largest_js_ts_file") else "inline"
            )
            lines += [
                "",
                f"**Static metrics:** {m['code_files']} code files / {m['total_loc']} LOC · "
                f"{m['app_js_ts_files']} JS/TS modules ({m['frontend_js_ts_files']} frontend) · "
                f"largest: {biggest} · deps: {m['dependency_count']} · tests: {m['test_files_count']} ({m['test_loc']}L)",
            ]

        sm = sc.get("smoke")
        if sm:
            checks = [
                f"boot {'✅' if sm.get('boot_ok') else '❌'}",
                f"models {'✅' if sm.get('models_ok') else '❌' if sm.get('models_ok') is False else '➖'}",
                f"stream {'✅' if sm.get('chat_ok') else '❌' if sm.get('chat_ok') is False else '➖'}",
                f"reload {'✅' if sm.get('reload_ok') else '❌' if sm.get('reload_ok') is False else '➖'}",
                f"offline {'✅' if sm.get('offline_ok') else '❌' if sm.get('offline_ok') is False else '➖'}",
                f"console errors: {len(sm.get('console_errors') or [])}",
                f"tests {'✅' if sm.get('tests_passed') else '❌' if sm.get('tests_ran') else '➖'}",
            ]
            lines += ["", "**Live mock-Ollama smoke:** " + " · ".join(checks)]

        lost = [c for c in sc["categories"] if c["points"] < c["weight"]]
        if lost:
            lines += ["", "Not credited: " + ", ".join(f"**{c['name']}**" for c in lost)]

    lines += [
        "",
        "---",
        f"_Deterministic hygiene + static rubric + mock-Ollama smoke ran in GitHub Actions (no LLM). "
        f"Add label `openhands:deep-review` or `openhands:auth-test` (or comment `{mention}`) for Stage 2 agent analysis._",
    ]
    return "\n".join(lines)


def build_openhands_dispatch(mode: str, result_dirs: list[str], mention: str = "@openhands") -> str:
    """Build a structured @openhands tag comment for Stage 2 agentic audit tasks."""
    targets = ", ".join(f"`results/{d}/`" for d in sorted(result_dirs)) or "the benchmark submission in this PR"
    if mode == "auth-test":
        return "\n".join([
            f"{mention} Please run the **Stage 2 Auth Mutation Test** (`chat-simple/audit/CHANGEABILITY.md` Part 1) against {targets}.",
            "",
            "Instructions:",
            "1. Copy the submission directory to a temporary workspace (do **not** commit changes to `results/`).",
            "2. Implement local username/password auth with salted hashes, HTTP-only session cookies, 401 protection on `/api/chat`, and per-user isolated conversation history.",
            "3. Re-run `chat-simple/audit/smoke.py` and the app's own test suite.",
            "4. Reply on this PR with: pass/fail, files touched & diff LOC, regressions found, and an auth-readiness assessment.",
        ])
    return "\n".join([
        f"{mention} Please run a **Stage 2 Deep Architectural & UX Review** (`chat-simple/audit/CHANGEABILITY.md` Part 2) on {targets}.",
        "",
        "Instructions:",
        "1. Review shipped source only (ignore any transcripts) for issues static detectors miss: markdown XSS / escaping bugs, NDJSON streaming edge cases, race conditions on abort/retry, and auth-seam modularity.",
        "2. Check how cleanly an engineer could plug in session auth and per-user persistence.",
        "3. Reply on this PR with concrete file:line findings and a concise qualitative summary (do not modify the benchmark submission).",
    ])


def _load_github_event() -> dict:
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if event_path and Path(event_path).is_file():
        return json.loads(Path(event_path).read_text("utf-8", "replace"))
    return {}


def main() -> int:
    ap = argparse.ArgumentParser(description="GitHub Actions CI auditor for benchmark PRs")
    ap.add_argument("--repo", default=".", help="path to checked-out benchmark repo")
    ap.add_argument("--base", help="base git ref (default: origin/<base_ref> from GITHUB_EVENT_PATH or origin/master)")
    ap.add_argument("--head", default="HEAD", help="head git ref (default: HEAD)")
    ap.add_argument("--title", help="PR title override")
    ap.add_argument("--pr-number", type=int, help="PR number override")
    ap.add_argument("--no-smoke", action="store_true", help="skip live mock-Ollama smoke checks")
    ap.add_argument("--screenshots-dir", help="directory to save smoke screenshots per run")
    ap.add_argument("--post-comment", action="store_true", help="upsert sticky PR comment via GITHUB_TOKEN")
    ap.add_argument("--dispatch-openhands", choices=("deep-review", "auth-test"),
                    help="post an @openhands Stage 2 dispatch comment on the PR and exit")
    ap.add_argument("--mention", default=os.environ.get("OPENHANDS_MENTION", "@openhands"),
                    help="mention handle for OpenHands dispatch (default: @openhands)")
    ap.add_argument("--fail-on-block", action="store_true",
                    help="exit non-zero if hygiene verdict is BLOCK or a runtime gate fails")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    event = _load_github_event()
    pr_meta = event.get("pull_request") or {}

    pr_number = args.pr_number or int(pr_meta.get("number") or 0)
    pr_title = args.title if args.title is not None else (pr_meta.get("title") or "")
    pr_body = pr_meta.get("body") or ""
    base_branch = (pr_meta.get("base") or {}).get("ref") or "master"
    base_ref = args.base or f"origin/{base_branch}"

    pr = collect_pr_from_git(repo, base_ref=base_ref, head_ref=args.head,
                             number=pr_number, title=pr_title, body=pr_body)

    if args.dispatch_openhands:
        body = build_openhands_dispatch(args.dispatch_openhands, sorted(pr.result_dirs()), mention=args.mention)
        print(body)
        token = os.environ.get("GITHUB_TOKEN", "")
        gh_repo = os.environ.get("GITHUB_REPOSITORY", "")
        if args.post_comment and token and gh_repo and pr_number:
            gh = GitHub(token, gh_repo)
            gh._request(
                f"https://api.github.com/repos/{gh_repo}/issues/{pr_number}/comments",
                method="POST",
                payload={"body": body},
            )
            print(f"Posted OpenHands {args.dispatch_openhands} dispatch on PR #{pr_number}")
        return 0

    report = audit(pr)
    shots = Path(args.screenshots_dir) if args.screenshots_dir else None
    report["scores"] = score_touched_runs(
        repo,
        pr.result_dirs(),
        run_live_smoke=not args.no_smoke,
        screenshots_root=shots,
    )

    comment = render_ci_comment(report, mention=args.mention)
    print(comment)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(comment + "\n")

    token = os.environ.get("GITHUB_TOKEN", "")
    gh_repo = os.environ.get("GITHUB_REPOSITORY", "")
    if args.post_comment and token and gh_repo and pr_number:
        gh = GitHub(token, gh_repo)
        action = gh.upsert_comment(pr_number, comment)
        print(f"PR #{pr_number}: audit comment {action}")

    gate_failed = any(sc.get("gate_failed") for sc in report["scores"])
    if args.fail_on_block and (report["verdict"] == "BLOCK" or gate_failed):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
