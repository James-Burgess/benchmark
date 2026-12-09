"""Rule engine for auditing PRs against James-Burgess/benchmark.

Deliberately pure: it takes already-fetched PR metadata and returns findings.
That keeps every rule testable without network access, and lets the automation
reuse the same rules against a live PR.
"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass, field

BLOCKING = "P1"
ADVISORY = "P2"

# Paths that must never appear in a result PR.
HARNESS_MARKERS = (".yaah/", "/.yaah")
JUNK_ARTIFACT_PATTERNS = (
    (re.compile(r"(^|/)node_modules/"), "node_modules directory"),
    (re.compile(r"(^|/)dist/"), "build output (dist/)"),
    (re.compile(r"(^|/)build/"), "build output (build/)"),
    (re.compile(r"\.tsbuildinfo$"), "incremental build cache (.tsbuildinfo)"),
    (re.compile(r"(^|/)\.DS_Store$"), "OS metadata (.DS_Store)"),
)
CREDENTIAL_PATTERNS = (
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}"), "OpenAI-style key"),
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "GitHub token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"(?i)\b(api[_-]?key|secret|password)\s*[:=]\s*['\"][^'\"]{12,}['\"]"), "hardcoded secret"),
)
ABSOLUTE_HOST_PATH = re.compile(
    r"(?:file://)?(/home/[A-Za-z0-9._-]+/|/Users/[A-Za-z0-9._-]+/|[A-Za-z]:\\\\Users\\\\[A-Za-z0-9._-]+)"
)


@dataclass
class Finding:
    id: str
    severity: str
    title: str
    status: str  # pass | fail | na
    evidence: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "severity": self.severity,
            "title": self.title,
            "status": self.status,
            "evidence": self.evidence,
        }


@dataclass
class PullRequest:
    number: int
    title: str
    body: str
    files: list[dict]  # [{filename, status, additions, deletions, patch?}]
    head_ref: str
    base_ref: str
    # Contents we were able to fetch, keyed by path. Optional: some rules need it.
    contents: dict[str, str] = field(default_factory=dict)
    existing_on_base: set[str] = field(default_factory=set)
    readme_text: str = ""

    def changed_paths(self) -> list[str]:
        return [f["filename"] for f in self.files]

    def added_paths(self) -> list[str]:
        return [f["filename"] for f in self.files if f["status"] == "added"]

    def result_dirs(self) -> set[str]:
        return {
            parts[1]
            for p in self.changed_paths()
            if len(parts := p.split("/")) > 2 and parts[0] == "results"
        }


# Paths a PR may touch that are not themselves a benchmark run. The audit
# itself lives here, and a PR that changes the judge must be allowed through
# or the rubric could never be fixed.
ALLOWED_OUTSIDE_RESULTS = ("README.md", ".github/workflows/benchmark-audit.yml")
# prompts/ is deliberately NOT here: editing a fixture redefines the task for
# every future run, which is the exact failure B1 exists to prevent.
AUDIT_PREFIXES = ("chat-simple/audit/", "chat-complex/audit/")


def _is_audit_path(path: str) -> bool:
    return path.startswith(AUDIT_PREFIXES) or path == ".github/workflows/benchmark-audit.yml"


def _result_dir_of(path: str) -> str | None:
    parts = path.split("/")
    if len(parts) > 2 and parts[0] == "results":
        return parts[1]
    return None


def _is_allowed_outside(path: str) -> bool:
    return path in ALLOWED_OUTSIDE_RESULTS or path.startswith(AUDIT_PREFIXES)


def check_scope(pr: PullRequest) -> Finding:
    by_path = {f["filename"]: f for f in pr.files}
    outside = [p for p in pr.changed_paths()
               if not p.startswith("results/") and not _is_allowed_outside(p)]
    if outside:
        return Finding("B1", BLOCKING, "Changes confined to results/ (plus README run index)",
                       "fail", [f"{p} (+{by_path[p]['additions']}/-{by_path[p]['deletions']})"
                                for p in outside][:15])
    touches_audit = any(_is_audit_path(p) for p in pr.changed_paths())
    if not pr.result_dirs() and not touches_audit:
        return Finding("B1", BLOCKING, "Changes confined to results/ (plus README run index)",
                       "fail", ["no results/<run> directory in the PR"])
    return Finding("B1", BLOCKING, "Changes confined to results/ (plus README run index)",
                   "pass", [f"{len(pr.result_dirs())} result dir(s): {', '.join(sorted(pr.result_dirs()))}"])


def check_run_identity(pr: PullRequest) -> Finding:
    """The dir name must be verifiable from committed evidence.

    `.yaah/` is blocked by B4, so identity has to come from a committed
    transcript or README — anything else makes the directory name a guess.
    """
    dirs = sorted(pr.result_dirs())
    if not dirs:
        # An audit or fixture PR has no run in it. That is out of scope for B2,
        # not a failure - B1 already decides whether such a PR is allowed.
        return Finding("B2", BLOCKING, "Result dir matches recorded run identity", "na",
                       ["no result directory in this PR"])
    evidence, failures = [], []
    for d in dirs:
        log = pr.contents.get(f"results/{d}/log.txt", "")
        readme = pr.contents.get(f"results/{d}/README.md", "")
        cmd = re.search(r"^[❯$>]\s*(\S.*)$", log, re.M)
        declared = re.search(r"(?im)^\s*(?:[-*]\s*)?(?:model|harness|run)\s*[:|]\s*(\S.*)$", readme)
        if cmd:
            evidence.append(f"{d}: transcript ran '{cmd.group(1)[:70].strip()}'")
        elif declared:
            evidence.append(f"{d}: README declares '{declared.group(1)[:70].strip()}'")
        else:
            failures.append(f"{d}: no committed transcript or README line naming the run/model")
    if failures:
        return Finding("B2", BLOCKING, "Result dir matches recorded run identity", "fail", failures)
    return Finding("B2", BLOCKING, "Result dir matches recorded run identity", "pass", evidence)


def check_prompt_pinned(pr: PullRequest) -> Finding:
    dirs = sorted(pr.result_dirs())
    failures, evidence = [], []
    for d in dirs:
        log = pr.contents.get(f"results/{d}/log.txt", "")
        readme = pr.contents.get(f"results/{d}/README.md", "")
        prompt_hits = re.findall(r"-p\s+\"([^\"]+)\"", log)
        task_refs = re.findall(r"prompts/([\w.-]+)/", readme + log)
        if prompt_hits:
            evidence.append(f"{d}: prompt '{prompt_hits[0][:80]}'")
        elif task_refs:
            evidence.append(f"{d}: references prompt fixture 'prompts/{task_refs[0]}/'")
        else:
            failures.append(f"{d}: no prompt text or prompts/<fixture> reference recorded")
    if failures:
        return Finding("B3", BLOCKING, "Result pins the prompt fixture it answered", "fail", failures)
    return Finding("B3", BLOCKING, "Result pins the prompt fixture it answered", "pass", evidence)


def check_no_harness_or_secrets(pr: PullRequest) -> Finding:
    evidence, failures = [], []
    for p in pr.changed_paths():
        if any(marker in p for marker in HARNESS_MARKERS):
            failures.append(f"{p}: harness metadata committed")
        if ABSOLUTE_HOST_PATH.search(p):
            failures.append(f"{p}: path contains an absolute host path")
        body = pr.contents.get(p)
        if not body:
            continue
        for pattern, label in CREDENTIAL_PATTERNS:
            hit = pattern.search(body)
            if hit:
                failures.append(f"{p}: {label} at offset {hit.start()}")
        paths = ABSOLUTE_HOST_PATH.findall(body)
        if paths:
            failures.append(f"{p}: {len(paths)} absolute host path(s), e.g. {paths[0]}")
    if failures:
        return Finding("B4", BLOCKING, "No harness metadata, secrets, or host paths", "fail", failures[:20])
    return Finding("B4", BLOCKING, "No harness metadata, secrets, or host paths", "pass",
                   [f"scanned {len(pr.changed_paths())} changed path(s)"])


def check_no_build_artifacts(pr: PullRequest) -> Finding:
    failures = []
    for p in pr.changed_paths():
        for pattern, label in JUNK_ARTIFACT_PATTERNS:
            if pattern.search(p):
                failures.append(f"{p}: {label}")
                break
    if failures:
        return Finding("B5", BLOCKING, "No vendored deps or build output committed", "fail", failures)
    return Finding("B5", BLOCKING, "No vendored deps or build output committed", "pass", [])


def check_no_reverts(pr: PullRequest) -> Finding:
    deleted = [f["filename"] for f in pr.files if f["status"] == "removed"]
    reverted = [p for p in pr.changed_paths()
                if p.startswith("prompts/") and p in pr.existing_on_base]
    if deleted or reverted:
        return Finding("B6", BLOCKING, "PR does not delete fixtures or prior results", "fail",
                       [f"deletes {p}" for p in deleted + reverted][:15])
    return Finding("B6", BLOCKING, "PR does not delete fixtures or prior results", "pass", [])


def check_runnable(pr: PullRequest) -> Finding:
    failures, evidence = [], []
    for d in sorted(pr.result_dirs()):
        pkg = pr.contents.get(f"results/{d}/package.json")
        if not pkg:
            evidence.append(f"{d}: no package.json (not a Node app or not documented)")
            continue
        try:
            manifest = json.loads(pkg)
        except json.JSONDecodeError:
            failures.append(f"{d}: package.json is not valid JSON")
            continue
        scripts = manifest.get("scripts") or {}
        if scripts.get("start") or scripts.get("dev"):
            evidence.append(f"{d}: scripts {sorted(scripts)}")
        else:
            failures.append(f"{d}: no start/dev script")
        deps = set(manifest.get("dependencies") or {}) | set(manifest.get("devDependencies") or {})
        if deps and not any(f"results/{d}/package-lock.json" == p or p.endswith("lock") for p in pr.changed_paths()):
            evidence.append(f"{d}: {len(deps)} deps declared, no lockfile")
    if failures:
        return Finding("A1", ADVISORY, "App runs from committed files", "fail", failures)
    return Finding("A1", ADVISORY, "App runs from committed files", "pass", evidence)


def check_result_readme(pr: PullRequest) -> Finding:
    missing = [d for d in sorted(pr.result_dirs()) if f"results/{d}/README.md" not in pr.changed_paths()]
    if missing:
        return Finding("A2", ADVISORY, "Result dir has a README", "fail",
                       [f"{d}: no README.md" for d in missing])
    return Finding("A2", ADVISORY, "Result dir has a README", "pass", [])


def check_verification_evidence(pr: PullRequest) -> Finding:
    """A claim of verification needs a re-runnable artifact, not prose.

    For a benchmark record the point of the claim is that someone else can
    re-check it, so require a declared test script or committed test files.
    """
    failures, evidence = [], []
    for d in sorted(pr.result_dirs()):
        texts = " ".join(pr.contents.get(f"results/{d}/{n}", "")
                         for n in ("README.md", "log.txt"))
        claims = re.search(r"(?i)\b(verified|tested|tests? pass|typecheck|e2e)\b", texts)
        if not claims:
            evidence.append(f"{d}: no verification claimed")
            continue
        pkg = pr.contents.get(f"results/{d}/package.json", "")
        try:
            scripts = (json.loads(pkg).get("scripts") or {}) if pkg else {}
        except json.JSONDecodeError:
            scripts = {}
        has_test_script = any("test" in name.lower() for name in scripts)
        test_files = [p for p in pr.added_paths()
                      if _result_dir_of(p) == d and re.search(r"(?i)(test|spec)\.", p)]
        if has_test_script or test_files:
            backed_by = [n for n, ok in (("test script", has_test_script),
                                         (f"{len(test_files)} test file(s)", bool(test_files))) if ok]
            evidence.append(f"{d}: claims verification, backed by {' and '.join(backed_by)}")
        else:
            failures.append(f"{d}: claims verification but ships no test script or test files")
    if failures:
        return Finding("A3", ADVISORY, "Verification claims are re-runnable", "fail", failures)
    return Finding("A3", ADVISORY, "Verification claims are re-runnable", "pass", evidence)


def _typo_variants(names: list[str]) -> list[tuple[str, str]]:
    """Pairs of names close enough to be one typo apart (transposition/1 edit)."""
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if a == b or abs(len(a) - len(b)) > 2:
                continue
            # Count differing positions; a transposition of two adjacent chars
            # is 2 differing positions but still one typo.
            if len(a) == len(b):
                diff = [k for k in range(len(a)) if a[k] != b[k]]
                swapped = (len(diff) == 2 and diff[1] == diff[0] + 1
                           and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
                if len(diff) == 1 or swapped:
                    pairs.append((a, b))
    return pairs


def check_junk_files(pr: PullRequest) -> Finding:
    """Typo-duplicate files in one directory mean an unreviewed dump."""
    failures = []
    for d in sorted(pr.result_dirs()):
        by_dir: dict[str, list[str]] = {}
        for p in pr.added_paths():
            if _result_dir_of(p) == d:
                by_dir.setdefault(posixpath.dirname(p), []).append(posixpath.basename(p))
        for directory, names in by_dir.items():
            for a, b in _typo_variants(sorted(names)):
                where = directory or f"results/{d}"
                failures.append(f"{where}: near-duplicate names '{a}' and '{b}'")
    if failures:
        return Finding("A4", ADVISORY, "No duplicate or junk files", "fail", sorted(set(failures)))
    return Finding("A4", ADVISORY, "No duplicate or junk files", "pass", [])


def check_naming(pr: PullRequest) -> Finding:
    if not pr.result_dirs():
        return Finding("A5", ADVISORY, "PR title/commit names the run", "na",
                       ["no run in this PR"])
    mentioned = re.search(
        r"(?i)\b(neon|hydrogen|carbon|argon|agy|yaah|yaas|beam|claude|sonnet|opus|gpt|gemini|qwen|deepseek|codex|ollama)\b",
        pr.title,
    )
    if not pr.title.strip():
        return Finding("A5", ADVISORY, "PR title/commit names the run", "fail", ["empty PR title"])
    if not mentioned:
        return Finding("A5", ADVISORY, "PR title/commit names the run", "fail",
                       [f"title '{pr.title}' names no model or harness"])
    return Finding("A5", ADVISORY, "PR title/commit names the run", "pass", [f"title '{pr.title}'"])


def check_run_indexed(pr: PullRequest) -> Finding:
    """The archive is only navigable if each run is listed under "History of runs"."""
    readme = pr.contents.get("README.md", "")
    if not readme:
        readme = pr.readme_text
    if not readme:
        return Finding("A6", ADVISORY, "Run registered in README index", "na",
                       ["README.md unavailable"])
    missing = []
    for d in sorted(pr.result_dirs()):
        if d not in readme:
            missing.append(f"{d}: not mentioned in README.md 'History of runs'")
    if missing:
        return Finding("A6", ADVISORY, "Run registered in README index", "fail", missing)
    return Finding("A6", ADVISORY, "Run registered in README index", "pass", [])


CHECKS = (
    check_scope, check_run_identity, check_prompt_pinned, check_no_harness_or_secrets,
    check_no_build_artifacts, check_no_reverts, check_runnable, check_result_readme,
    check_verification_evidence, check_junk_files, check_naming, check_run_indexed,
)


def verdict(findings: list[Finding]) -> str:
    p1 = [f for f in findings if f.severity == BLOCKING and f.status == "fail"]
    p2 = [f for f in findings if f.severity == ADVISORY and f.status == "fail"]
    if p1:
        return "BLOCK"
    if len(p2) >= 2:
        return "REQUEST_CHANGES"
    if p2:
        return "APPROVE_WITH_NOTES"
    return "APPROVE"


def audit(pr: PullRequest) -> dict:
    findings = [check(pr) for check in CHECKS]
    return {
        "pr": pr.number,
        "title": pr.title,
        "verdict": verdict(findings),
        "findings": [f.as_dict() for f in findings],
    }
