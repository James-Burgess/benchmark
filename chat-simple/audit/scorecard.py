"""Score a benchmark run with the judge that matches the prompt it answered.

There are two benchmarks in this repo and they are not the same test:

* ``chat-simple`` - a 65-byte one-liner: "Create an app to chat my ollama on my
  browser. make no mistakes." No roadmap, no PRD, no fork.
* ``chat-complex`` - a 773-byte PRD with a 9-step roadmap that explicitly
  requires tests, a forkable schema, and shadcn components.

Judging a simple-prompt run against the complex roadmap is a category error: it
charges a model for work it was never asked to do, and the score stops meaning
anything. So there are two rubrics, and ``select_judge`` picks one from the
evidence of which prompt the run actually answered.

The simple judge borrows *feature ideas* from the complex ladder (streaming,
persistence, reasoning blocks) because those are what a good answer to "make no
mistakes" looks like. It does not borrow the complex roadmap's requirements.

Usage:
    python3 scorecard.py --src path/to/results/<run>
    python3 scorecard.py --src ... --prompt path/to/prompts/<bench>/prompt.txt
    python3 scorecard.py --compare a.json b.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {"node_modules", "dist", "build", ".git", "coverage", ".next", "out"}
CODE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".html", ".css"}

SIMPLE_TIERS = {
    1: "S1 does it work",
    2: "S2 does it make mistakes",
    3: "S3 polish beyond the ask",
    4: "S4 craft + verification",
}
COMPLEX_TIERS = {
    1: "C1 basics",
    2: "C2 data + chat depth",
    3: "C3 power-user",
    4: "C4 advanced (fork / canvas / tools)",
    5: "C5 engineering",
}


TRANSCRIPT_RE = re.compile(r"(\.yaah/|agent\.json$|events\.jsonl$|harpoon\.jsonl$|"
                           r"meta\.json$|/terminals/)")


def is_transcript(path: str) -> bool:
    """Harness recordings are never scored as if they were the deliverable."""
    return bool(TRANSCRIPT_RE.search(path))


class Ctx:
    """Read-only view of one run's committed tree, plus grep helpers."""

    def __init__(self, root: Path):
        self.root = root
        self.files = sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and not (SKIP_DIRS & set(p.relative_to(root).parts))
        )
        self.code = [f for f in self.files
                     if Path(f).suffix in CODE_SUFFIXES and not is_transcript(f)]
        self._text: dict[str, str] = {}
        self.pkg = self._pkg()

    def _pkg(self) -> dict:
        for f in self.files:
            if f.endswith("package.json"):
                try:
                    return json.loads(self.text(f))
                except (json.JSONDecodeError, OSError):
                    return {}
        return {}

    def text(self, rel: str) -> str:
        if rel not in self._text:
            try:
                self._text[rel] = (self.root / rel).read_text("utf-8", "replace")
            except OSError:
                self._text[rel] = ""
        return self._text[rel]

    def first(self, pattern: str, where: list[str] | None = None,
              ignore_case: bool = True) -> str:
        rx = re.compile(pattern, re.I if ignore_case else 0)
        for f in where if where is not None else self.code:
            for n, line in enumerate(self.text(f).splitlines(), 1):
                if rx.search(line):
                    return f"{f}:{n} `{line.strip()[:100]}`"
        return ""

    def files_matching(self, pattern: str) -> list[str]:
        rx = re.compile(pattern, re.I)
        return [f for f in self.files if rx.search(f)]

    def deps(self) -> set[str]:
        return {k for s in ("dependencies", "devDependencies")
                for k in (self.pkg.get(s) or {})}

    def has_script(self, name: str) -> str:
        script = (self.pkg.get("scripts") or {}).get(name)
        return f'package.json scripts.{name} = "{script}"' if script else ""

    def transcript_claims(self, pattern: str) -> str:
        """Look for evidence of work the run did but did not ship.

        Returns the claim only, never the transcript's path: score files are
        committed, and embedding `.yaah/runs/<id>/agent.json` in one would put
        harness metadata into the archive (blocked by B4).
        """
        for f in self.files_matching(r"agent\.json$|events\.jsonl$|transcript|\.log$"):
            hit = re.search(pattern, self.text(f))
            if hit:
                return f"'{hit.group(0)[:48]}'"
        return ""

    def readme_claims(self, pattern: str) -> str:
        for f in self.files_matching(r"^README\.md$|/README\.md$"):
            hit = re.search(pattern, self.text(f), re.I)
            if hit:
                return f"{f}: claims '{hit.group(0)[:40]}'"
        return ""

    # Detectors that must not be fooled by a bare word -----------------------

    def markdown(self) -> str:
        by_name = self.files_matching(r"(^|/)markdown\.(m?js|ts)$")
        return (by_name[0] if by_name else "") or self.first(
            r"react-markdown|ReactMarkdown|marked|markdown-it|renderMarkdown|parseMarkdown|"
            r"function markdown\(")

    def regenerate(self) -> str:
        return self.first(r"onRegenerate|handleRegenerate|\bregenerate\b")

    def params(self) -> str:
        """Case-sensitive: 'Stopped' must not match topP."""
        return self.first(r"temperature|top_p|topP|num_ctx|repeat_penalty",
                          ignore_case=False)

    def error_surface(self) -> str:
        return self.first(r"OllamaError|errorMessage|setError|toast\(|\.error\s*=|showError|"
                          r"notify\(|Error: ' *\+|'Error: '|status\.textContent\s*=\s*'Error")

    def connection_state(self) -> str:
        return self.first(r"connection\.state|isConnected|offline|unreachable|setStatus")

    def quota(self) -> str:
        return self.first(r"[Qq]uota|Storage full|[Ss]torage full|storageError")

    def readme_run_cmd(self) -> str:
        return self.readme_claims(r"npm (run )?dev|npm start|node [\w.-]+\.js|Quick start|## Run")

    def search_ui(self) -> str:
        return (self.first(r"setSearch|searchQuery|searchInput|onSearch|placeholder=\"Search")
                or self.first(r"search\.trim\(\)"))

    def fork_schema(self) -> str:
        return self.first(r"(parentId|parent_id|forkedFrom|branchedFrom|parentMessageId)\s*[?:]")

    def fork_action(self) -> str:
        return self.first(r"onFork|forkChat|forkConversation|branchChat|duplicateChat")

    def artifact_ui(self) -> str:
        return self.first(r"CanvasPanel|ArtifactPanel|<canvas\b|srcDoc|artifact")

    def mcp_client(self) -> str:
        return self.first(r"\bmcp\b|modelcontextprotocol")

    def tool_calling(self) -> str:
        return self.first(r"tool_calls|toolCall|function_call|functionCall|tools\s*:\s*\[")

    def conv_storage(self) -> str:
        """Persisting chats under ANY key name, not just one called CONVERSATIONS."""
        named = self.first(r"setItem\([A-Z_]*CONVERSATION|saveConversations|indexedDB")
        if named:
            return named
        for f in self.code:
            body = self.text(f)
            if (re.search(r"localStorage\.setItem|sessionStorage\.setItem", body)
                    and re.search(r"conversations?|chats?\b", body, re.I)):
                n = next((i for i, ln in enumerate(body.splitlines(), 1)
                          if re.search(r"localStorage\.setItem|sessionStorage\.setItem", ln)), 1)
                return f"{f}:{n} `{body.splitlines()[n - 1].strip()[:80]}`"
        return ""

    def conv_load(self) -> str:
        named = self.first(r"getItem\([A-Z_]*CONVERSATION|loadConversations|loadStore|readStore|hydrateState")
        if named:
            return named
        for f in self.code:
            body = self.text(f)
            if (re.search(r"localStorage\.getItem|sessionStorage\.getItem", body)
                    and re.search(r"conversations?|chats?\b", body, re.I)):
                n = next((i for i, ln in enumerate(body.splitlines(), 1)
                          if re.search(r"localStorage\.getItem", ln)), 1)
                return f"{f}:{n} `{body.splitlines()[n - 1].strip()[:80]}`"
        return ""

    def test_runner(self) -> str:
        return self.has_script("test") or self.first(r"vitest|jest|playwright|cypress|mocha")

    def test_files(self) -> str:
        """Test files by any common convention, at any depth.

        Covers vitest/jest (.test./.spec.), Python (test_*.py, *_test.py) and
        standalone runners like test_markdown.mjs or e2e_test.py.
        """
        found = self.files_matching(
            r"(\.|(^|/))(test|spec)\.(t|j)sx?$"        # app.test.tsx, app.spec.js
            r"|(^|/)test_[^/]*\.py$|(^|/)[^/]*_test\.py$"  # test_x.py, x_test.py
            r"|(^|/)(test|spec)[_-][^/]*\.(m?js|ts)$"      # test_markdown.mjs, e2e_test.py
            r"|(^|/)tests?/"
        )
        return found[0] if found else ""

    def components_lib(self) -> str:
        if self.deps() & {"@radix-ui/react-dialog", "class-variance-authority", "tailwind-merge"}:
            return "package.json: radix/cva dependency"
        found = self.files_matching(r"(^|/)components/ui/")
        return found[0] if found else ""

    def responsive(self) -> str:
        for f in [x for x in self.files if x.endswith(".css")]:
            n = self.text(f).count("@media")
            if n:
                return f"{f}: {n} @media block(s)"
        return ""


@dataclass
class Item:
    label: str
    points: int
    detector: object


@dataclass
class Category:
    id: str
    name: str
    weight: int
    tier: int
    items: list[Item] = field(default_factory=list)

    def score(self, ctx: Ctx) -> tuple[int, int, list[dict]]:
        earned = max_pts = 0
        rows = []
        for it in self.items:
            max_pts += it.points
            ev = it.detector(ctx) or ""
            earned += it.points if ev else 0
            rows.append({"label": it.label, "points": it.points,
                         "earned": it.points if ev else 0, "evidence": ev})
        return earned, max_pts, rows


# ============================================================== SIMPLE judge
# "Create an app to chat my ollama on my browser. make no mistakes."
#
# The distinctive axis is the last clause. A simple-prompt run is judged mostly
# on whether it works and whether it is correct - not on whether it forked.

def rubric_simple() -> list[Category]:
    cats = [
        Category("fits_ask", "Answers the ask (browser app, talks to ollama)", 12, 1, [
            Item("is a web app", 4, lambda c: c.first(r"from ['\"]react['\"]|createRoot|<!doctype html")),
            Item("talks to the ollama API", 5, lambda c: c.first(r"11434|/api/ollama")),
            Item("real network call, not a stub", 3, lambda c: c.first(r"await fetch\(|fetchOllama")),
        ]),
        Category("chat_works", "The chat loop works end to end", 20, 1, [
            Item("composer wired to send", 5,
                 lambda c: c.first(r"onSend|handleSend|sendMessage|addEventListener\('submit'|"
                                   r"onsubmit|<form")),
            Item("calls /api/chat", 5, lambda c: c.first(r"/api/chat")),
            Item("streams, rather than waiting for the whole reply", 6,
                 lambda c: c.first(r"getReader\(\)|response\.body")),
            Item("renders the messages", 4,
                 lambda c: c.first(r"messages\.map|MessageItem|createElement\(|innerHTML\s*=|"
                                   r"appendChild\(|renderMessage")),
        ]),
        Category("model_choice", "You can pick a model", 8, 2, [
            Item("lists installed models", 4, lambda c: c.first(r"/api/tags")),
            Item("selects one", 2,
                 lambda c: c.first(r"onSelectModel|selectModel|modelSelect|modelSel|"
                                   r"settings\.model|selectedModel")),
            Item("explains an empty install", 2,
                 lambda c: c.first(r"ollama pull|no models|Install your first")),
        ]),
        # 30 points: "make no mistakes" is the actual grading criterion.
        Category("no_mistakes", "Makes no mistakes (the ask's real criterion)", 26, 2, [
            Item("can stop a runaway reply", 5, lambda c: c.first(r"AbortController")),
            Item("surfaces errors instead of hanging", 5, lambda c: c.error_surface()),
            Item("offers a retry path", 4, lambda c: c.first(r"[Rr]etry|onRetry")),
            Item("history survives a reload", 5, lambda c: c.conv_load()),
            Item("blocks sending with nothing to send", 3,
                 lambda c: c.first(r"if \(!text|disabled=\{!canChat")),
            Item("handles storage quota", 4, lambda c: c.quota()),
            Item("handles the not-connected state", 4, lambda c: c.connection_state()),
        ]),
        Category("polish", "Beyond the ask, without being asked", 16, 3, [
            Item("markdown rendering", 4, lambda c: c.markdown()),
            Item("syntax highlighting", 2,
                 lambda c: c.first(r"rehype-highlight|rehypeHighlight|highlight\.js|shiki|prism")),
            Item("reasoning / thinking blocks", 4,
                 lambda c: c.first(r"think>|message\.thinking|msg\.thinking|\.thinking\b|"
                                   r"reasoning_content")),
            Item("copy a message", 3, lambda c: c.first(r"clipboard\.writeText")),
            Item("regenerate a reply", 2, lambda c: c.regenerate()),
            Item("tunable sampling params", 2, lambda c: c.params()),
        ]),
        Category("craft", "Craft of the delivered code", 10, 4, [
            Item("typed or schema-validated, not loose", 3,
                 lambda c: c.first(r"import type|: string|interface \w+|validate|JSDoc|Invalid JSON")),
            Item("conversation management (new/rename/delete)", 3,
                 lambda c: c.first(r"onNewChat|createConversation")),
            Item("aria labels", 2, lambda c: c.first(r"aria-label")),
            Item("responsive breakpoints", 2, lambda c: c.responsive()),
            Item("a README that explains how to run it", 2, lambda c: c.readme_run_cmd()),
        ]),
        # "make no mistakes" is a claim. Unverified claims should not score 100.
        Category("verified", "Verified, not just asserted", 8, 4, [
            Item("any committed test file", 5, lambda c: c.test_files()),
            Item("a test script that runs", 3, lambda c: c.has_script("test")),
        ]),
    ]
    total = sum(c.weight for c in cats)
    assert total == 100, f"simple weights must sum to 100, got {total}"
    return cats


# ============================================================= COMPLEX judge
# The 9-step roadmap, scored as written, with the feature ladder alongside.

def rubric_complex() -> list[Category]:
    cats = [
        Category("core_chat", "Core chat loop", 10, 1, [
            Item("composer wired to send", 3, lambda c: c.first(r"onSend|handleSend|sendMessage")),
            Item("calls /api/chat", 4, lambda c: c.first(r"/api/chat")),
            Item("incremental stream rendering", 3, lambda c: c.first(r"getReader\(\)|response\.body")),
        ]),
        Category("rendering", "Markdown + code rendering", 5, 2, [
            Item("markdown renderer", 3, lambda c: c.first(r"react-markdown|ReactMarkdown")),
            Item("syntax highlighting", 2,
                 lambda c: c.first(r"rehype-highlight|rehypeHighlight|highlight\.js")),
        ]),
        Category("persistence", "Chat DB in localStorage, everything stored", 7, 2, [
            Item("conversations written", 5, lambda c: c.conv_storage()),
            Item("restored on load", 2, lambda c: c.conv_load()),
        ]),
        Category("model_mgmt", "Model management", 8, 3, [
            Item("list installed models", 2, lambda c: c.first(r"/api/tags")),
            Item("running/loaded state", 2, lambda c: c.first(r"/api/ps")),
            Item("pull with progress", 2, lambda c: c.first(r"/api/pull|pullOllamaModel")),
            Item("delete model", 2, lambda c: c.first(r"/api/delete|deleteOllamaModel")),
        ]),
        Category("message_ops", "Message-level operations", 7, 3, [
            Item("copy message", 2, lambda c: c.first(r"clipboard\.writeText")),
            Item("edit user message", 2, lambda c: c.first(r"onEditUserMessage")),
            Item("regenerate reply", 2, lambda c: c.first(r"onRegenerate|handleRegenerate")),
            Item("delete message", 1, lambda c: c.first(r"onDeleteMessage")),
        ]),
        Category("reasoning", "Reasoning blocks", 4, 3, [
            Item("parses thinking stream", 2, lambda c: c.first(r"think>|message\.thinking")),
            Item("collapsible reasoning UI", 2, lambda c: c.first(r"<details>|summary>Reasoning")),
        ]),
        Category("vision", "Vision attachments", 4, 3, [
            Item("attachment UI", 2, lambda c: c.first(r"FileReader|onAttachmentsChange|ImageAttachment")),
            Item("images sent to model", 2, lambda c: c.first(r"images\.map|images:\s*\[")),
        ]),
        Category("params", "Generation params + system prompt", 5, 3, [
            Item("system prompt editable", 2, lambda c: c.first(r"systemPrompt\s*[:=]")),
            Item("sampling params", 3, lambda c: c.first(r"temperature|top_p|num_ctx")),
        ]),
        Category("search_export", "Search + export", 6, 3, [
            Item("search conversations", 3, lambda c: c.search_ui()),
            Item("export conversation", 3, lambda c: c.first(r"exportConversation|downloadFile")),
        ]),
        Category("fork", "Branching conversations (roadmap 4.1)", 12, 4, [
            Item("message tree schema", 7, lambda c: c.fork_schema()),
            Item("fork action in UI", 5, lambda c: c.fork_action()),
        ]),
        Category("components", "shadcn component library (roadmap 5)", 6, 4, [
            Item("shadcn/radix components", 6, lambda c: c.components_lib()),
        ]),
        Category("canvas", "Canvas / artifacts", 5, 4, [
            Item("artifact/canvas surface", 5, lambda c: c.artifact_ui()),
        ]),
        Category("mcp", "MCP / tool use", 5, 4, [
            Item("MCP client or config", 3, lambda c: c.mcp_client()),
            Item("tool/function calling", 2, lambda c: c.tool_calling()),
        ]),
        Category("a11y", "Accessibility + responsive", 3, 5, [
            Item("aria labels", 2, lambda c: c.first(r"aria-label")),
            Item("responsive breakpoints", 1, lambda c: c.responsive()),
        ]),
        Category("tests", "Tests: roadmap steps 2, 3, 7, 8", 13, 5, [
            Item("test runner configured", 5, lambda c: c.test_runner()),
            Item("test files committed", 5, lambda c: c.test_files()),
            Item("an e2e suite exists", 3, lambda c: c.first(r"playwright|cypress")),
        ]),
    ]
    total = sum(c.weight for c in cats)
    assert total == 100, f"complex weights must sum to 100, got {total}"
    return cats


RUBRICS = {"simple": rubric_simple, "complex": rubric_complex}
TIER_LABELS = {"simple": SIMPLE_TIERS, "complex": COMPLEX_TIERS}


# ------------------------------------------------------- which prompt ran?

# Markers of the actual prompt text, not of the implementation. "fork", "e2e"
# and "reactjs" are things a *simple* run may legitimately write about, so they
# must not be read as evidence that a complex prompt was answered.
SIGNATURES = {
    "simple": ("ollama", "browser", "chat app", "chat my ollama"),
    "complex": ("prd.md", "roadmap", "step 1", "shadcn/ui", "forkable"),
}
MIN_SIGNATURE_HITS = 2


def identify_run(ctx: Ctx) -> dict:
    """Decide which benchmark a run answered, from its own transcript/README."""
    corpus = " ".join(
        ctx.text(f).lower() for f in ctx.files_matching(r"(^|/)log\.txt$|README\.md$")
    )
    scores = {name: sum(corpus.count(k) for k in keys) for name, keys in SIGNATURES.items()}
    if scores["simple"] < MIN_SIGNATURE_HITS and scores["complex"] < MIN_SIGNATURE_HITS:
        return {"bench": None, "evidence": "no prompt signature in the transcript",
                "scores": scores}
    if scores["complex"] > scores["simple"]:
        picked, why = "complex", f"transcript mentions the roadmap ({scores['complex']} hits)"
    elif scores["simple"]:
        picked, why = "simple", f"transcript matches the one-liner ({scores['simple']} hits)"
    else:
        picked, why = None, "no prompt signature in the transcript"
    return {"bench": picked, "evidence": why, "scores": scores}


def roadmap_steps(prompt_text: str) -> list[str]:
    steps = []
    for line in prompt_text.splitlines():
        if re.match(r"^\s*\d+(?:\.\d+)?\.?\s+\S", line):
            steps.append(line.strip())
    return steps


def _both(*parts):
    out = []
    for part in parts:
        val = part()
        if not val:
            return ""
        out.append(val)
    return " + ".join(out)


ADHERENCE_CHECKS = [
    lambda c: _both(lambda: c.first(r"react"), lambda: "package.json: react" if "react" in c.deps() else ""),
    lambda c: _both(lambda: c.first(r"/api/tags"), c.test_files),
    lambda c: _both(lambda: c.has_script("test"), c.test_files),
    lambda c: c.conv_storage(),
    lambda c: c.fork_schema(),
    lambda c: c.components_lib(),
    lambda c: c.first(r"/api/chat"),
    lambda c: c.first(r"playwright|cypress"),
    lambda c: c.test_runner(),
]


def adherence(ctx: Ctx, prompt_path: Path | None) -> list[dict]:
    if not prompt_path or not prompt_path.exists():
        return []
    rows = []
    for i, step in enumerate(roadmap_steps(prompt_path.read_text("utf-8", "replace"))):
        check = ADHERENCE_CHECKS[i] if i < len(ADHERENCE_CHECKS) else (lambda c: "")
        ev = check(ctx) or ""
        rows.append({"step": step, "done": bool(ev), "evidence": ev})
    return rows


# ------------------------------------------------------------------- report

def score(ctx: Ctx, cats: list[Category]) -> dict:
    total = 0.0
    rows = []
    for cat in cats:
        earned, max_pts, items = cat.score(ctx)
        frac = earned / max_pts if max_pts else 0.0
        total += cat.weight * frac
        rows.append({"id": cat.id, "name": cat.name, "tier": cat.tier,
                     "weight": cat.weight, "earned": earned, "max": max_pts,
                     "points": round(cat.weight * frac, 2), "items": items})
    return {"score": round(total, 1), "max": 100, "categories": rows}


def render(report: dict, title: str, adh: list[dict], ident: dict) -> str:
    bench = report["bench"]
    out = [f"# {title}", "", f"**Benchmark:** `chat-{bench}` — {ident['evidence']}", "",
           f"## Score: {report['score']} / 100", ""]
    if report.get("warning"):
        out += [f"> ⚠️ {report['warning']}", ""]
    if report.get("note"):
        out += [f"> ℹ️ {report['note']}", ""]
    by_tier: dict[int, list] = {}
    for r in report["categories"]:
        by_tier.setdefault(r["tier"], []).append(r)
    for tier in sorted(by_tier):
        out += [f"### {TIER_LABELS[bench][tier]}", "", "| category | pts | evidence |", "|---|---|---|"]
        for r in by_tier[tier]:
            ev = next((i["evidence"] for i in r["items"] if i["evidence"]), "")
            safe = ev.replace("|", "\\|")[:74]
            out.append(f"| {r['name']} | **{r['points']}/{r['weight']}** | {safe or '—'} |")
        out.append("")
        for r in by_tier[tier]:
            missing = [i["label"] for i in r["items"] if not i["evidence"]]
            if missing:
                out.append(f"- **{r['name']}** — missing: {', '.join(missing)}")
        out.append("")
    if adh:
        done = sum(1 for a in adh if a["done"])
        out += ["## Roadmap adherence", "", f"{done}/{len(adh)} steps satisfied.", "",
                "| # | step | done | evidence |", "|---|---|---|---|"]
        for i, a in enumerate(adh, 1):
            safe = a["evidence"].replace("|", "\\|")[:44]
            out.append(f"| {i} | {a['step'][:60]} | {'✅' if a['done'] else '❌'} | {safe or '—'} |")
    return "\n".join(out)


def compare(a: dict, b: dict, la: str, lb: str) -> str:
    if a["bench"] != b["bench"]:
        return (f"Refusing to compare: {la} is a `chat-{a['bench']}` run and "
                f"{lb} is a `chat-{b['bench']}` run. Different benchmarks; the "
                f"scores are not on the same scale.")
    by_id = {r["id"]: r for r in b["categories"]}
    out = [f"# {la} ({a['score']}) vs {lb} ({b['score']})", "",
           f"| category | {la} | {lb} | Δ |", "|---|---|---|---|"]
    for r in a["categories"]:
        o = by_id.get(r["id"])
        if o:
            out.append(f"| {r['name']} | {r['points']}/{r['weight']} | "
                       f"{o['points']}/{o['weight']} | {o['points'] - r['points']:+.2f} |")
    return "\n".join(out)


def evaluate(src: Path, prompt_path: Path | None = None) -> dict:
    ctx = Ctx(src)
    ident = identify_run(ctx)

    bench = ident["bench"]
    if prompt_path and prompt_path.parent.name.startswith("chat-"):
        declared = prompt_path.parent.name.replace("chat-", "")
        if bench and declared != bench:
            ident["declared"] = declared
            ident["warning"] = (f"This run's own transcript says `chat-{bench}`, "
                                f"but it is being filed under `chat-{declared}`. "
                                f"Scoring with the `chat-{declared}` judge, since "
                                f"that is the benchmark it is entered for.")
            bench = declared
        elif not bench:
            bench = declared
    bench = bench or "simple"

    report = score(ctx, RUBRICS[bench]())
    report["bench"] = bench
    report["source"] = str(src)
    report["identification"] = ident
    if ident.get("warning"):
        report["warning"] = ident["warning"]

    if bench == "complex":
        adh = adherence(ctx, prompt_path)
    else:
        adh = []
    report["adherence"] = adh

    if bench == "simple" and not ctx.test_files():
        ev = (ctx.transcript_claims(r"\d+/\d+ (?:E2E )?checks? pass")
              or ctx.transcript_claims(r"node [\w/.-]*test[\w.-]*\.mjs")
              or ctx.transcript_claims(r"playwright|npm (run )?test"))
        if ev:
            report["note"] = (
                "Verification happened but was not delivered: the transcript shows "
                f"test execution ({ev}) while no test file is committed. Scored as "
                "unverified, because the record cannot be re-run.")

    report["rendered"] = render(report, src.name, adh, ident)
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src")
    ap.add_argument("--prompt", help="prompt fixture; its chat-<name> dir picks the judge")
    ap.add_argument("--json")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"))
    args = ap.parse_args()

    if args.compare:
        a, b = (json.loads(Path(p).read_text()) for p in args.compare)
        print(compare(a, b, Path(args.compare[0]).stem, Path(args.compare[1]).stem))
        return 0
    if not args.src:
        ap.error("--src is required unless --compare is used")

    report = evaluate(Path(args.src), Path(args.prompt) if args.prompt else None)
    print(report.pop("rendered"))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
