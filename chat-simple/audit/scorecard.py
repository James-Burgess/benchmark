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

The simple judge rewards correctness ("make no mistakes"), modularity and
changeability (auth-readiness), real verification, and scoped polish — while
keeping runtime efficiency (tokens, wall time, interventions) in a separate
leaderboard view so cost never distorts quality.

Usage:
    python3 scorecard.py --src path/to/results/<run>
    python3 scorecard.py --src ... --prompt path/to/prompts/<bench>/prompt.txt
    python3 scorecard.py --src ... --smoke path/to/smoke.json
    python3 scorecard.py --compare a.json b.json
    python3 scorecard.py --leaderboard results/*.json --efficiency efficiency.json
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
JS_TS_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"}
CONFIG_FILE_RE = re.compile(
    r"(^|/)(vite|vitest|jest|eslint|prettier|postcss|tailwind|webpack|rollup|babel|playwright)\.config\."
)
TEST_FILE_RE = re.compile(
    r"(\.|(^|/))(test|spec)\.(t|j)sx?$"
    r"|(^|/)test_[^/]*\.py$|(^|/)[^/]*_test\.py$"
    r"|(^|/)(test|spec)[_-][^/]*\.(m?js|ts)$"
    r"|(^|/)tests?/",
    re.I,
)
SERVER_FILE_RE = re.compile(r"(^|/)(server|backend/server|api/server)\.(m?js|cjs|ts)$", re.I)

RUNTIME_GATE_CAP = 40.0

SIMPLE_TIERS = {
    1: "S1 does it work",
    2: "S2 does it make mistakes",
    3: "S3 architecture & scope",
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


def is_test_file(path: str) -> bool:
    return bool(TEST_FILE_RE.search(path)) and not is_transcript(path)


class Ctx:
    """Read-only view of one run's committed tree, plus grep and metric helpers."""

    def __init__(self, root: Path):
        self.root = root
        self.files = sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and not (SKIP_DIRS & set(p.relative_to(root).parts))
        )
        self.code = [f for f in self.files
                     if Path(f).suffix in CODE_SUFFIXES and not is_transcript(f)]
        self.js_ts = [f for f in self.code if Path(f).suffix in JS_TS_SUFFIXES]
        self.test_paths = [f for f in self.files if is_test_file(f)]
        self.app_js_ts = [
            f for f in self.js_ts
            if not is_test_file(f) and not CONFIG_FILE_RE.search(f)
        ]
        self.frontend_js_ts = [
            f for f in self.app_js_ts
            if not SERVER_FILE_RE.search(f)
        ]
        self._text: dict[str, str] = {}
        self.pkg = self._pkg()

    def _pkg(self) -> dict:
        # Prefer root package.json over nested ones (e.g. public/package.json).
        if "package.json" in self.files:
            try:
                return json.loads(self.text("package.json"))
            except (json.JSONDecodeError, OSError):
                return {}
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

    def loc(self, rel: str) -> int:
        return len(self.text(rel).splitlines())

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

    def renders_messages(self) -> str:
        """Prefer explicit message-rendering evidence before generic DOM calls."""
        return (
            self.first(r"messages\.map|MessageItem|renderMessages?|addMsg|appendMessage|createMessage")
            or self.first(r"createElement\(|innerHTML\s*=|appendChild\(")
        )

    def abort_stream(self) -> str:
        """Instantiating AbortController without ever calling .abort() cannot stop a stream."""
        ctrl = self.first(r"AbortController")
        if not ctrl:
            return ""
        abort_call = self.first(r"\.abort\(")
        if not abort_call:
            return ""
        return f"{ctrl} + {abort_call}"

    def markdown(self) -> str:
        by_name = self.files_matching(r"(^|/)markdown\.(m?js|ts)$")
        return (by_name[0] if by_name else "") or self.first(
            r"react-markdown|ReactMarkdown|marked|markdown-it|renderMarkdown|parseMarkdown|"
            r"function markdown\(")

    def reasoning_blocks(self) -> str:
        """Ignore CSS selectors like `.thinking { opacity: .6 }` for loading states."""
        rx = re.compile(
            r"think>|message\.thinking|msg\.thinking|reasoning_content|"
            r"\b(?:chunk|data|obj|delta|part|res|item|m|assistant|entry)\.thinking\b",
            re.I,
        )
        for f in self.code:
            if Path(f).suffix == ".css":
                continue
            for n, line in enumerate(self.text(f).splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith(".thinking"):
                    continue
                if rx.search(line):
                    return f"{f}:{n} `{stripped[:100]}`"
        return ""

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
        """Avoid matching DOM `node.isConnected` as Ollama connection state."""
        rx = re.compile(
            r"connection\.state|\boffline\b|\bunreachable\b|setStatus\(|"
            r"state\.healthy|ollamaConnected|(?<![.\w])isConnected\b",
            re.I,
        )
        for f in self.code:
            if Path(f).suffix == ".css":
                continue
            for n, line in enumerate(self.text(f).splitlines(), 1):
                if rx.search(line):
                    return f"{f}:{n} `{line.strip()[:100]}`"
        return ""

    def quota(self) -> str:
        return self.first(r"[Qq]uota|Storage full|[Ss]torage full|storageError")

    def typed_or_validated(self) -> str:
        """Check TS types, JSDoc, or server request validation — never HTML prose like 'chat interface for'."""
        ts_hit = self.first(
            r"import type\b|\binterface [A-Z]\w*|\btype [A-Z]\w*\s*=|:\s*(?:string|number|boolean)\b",
            where=self.js_ts,
            ignore_case=False,
        )
        if ts_hit:
            return ts_hit
        return self.first(
            r"\bvalidate[A-Z]\w*|Invalid JSON|Body must be a JSON|@param\s*\{|zod|ajv|valibot",
            where=self.js_ts,
            ignore_case=False,
        )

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

    def _storage_window(self, op_pattern: str) -> str:
        """Match localStorage/sessionStorage calls that actually store/load chats (not settings)."""
        op_rx = re.compile(op_pattern)
        settings_fn_rx = re.compile(r"\b(?:load|save)Settings\b", re.I)
        chat_rx = re.compile(r"\b(?:conversations?|chats|messages|history)\b|STORAGE_CHATS", re.I)
        for f in self.code:
            lines = self.text(f).splitlines()
            for idx, line in enumerate(lines):
                if not op_rx.search(line):
                    continue
                header = "\n".join(lines[max(0, idx - 4):idx + 1])
                if settings_fn_rx.search(header):
                    continue
                window = "\n".join(lines[max(0, idx - 6):min(len(lines), idx + 12)])
                if chat_rx.search(window):
                    return f"{f}:{idx + 1} `{line.strip()[:80]}`"
        return ""

    def conv_storage(self) -> str:
        """Persisting chats under ANY key name, not just one called CONVERSATIONS."""
        named = self.first(r"setItem\([A-Z_]*(?:CONVERSATION|CHAT)|saveConversations|saveChats|indexedDB")
        if named:
            return named
        return self._storage_window(r"(?:localStorage|sessionStorage)\.setItem")

    def conv_load(self) -> str:
        named = self.first(
            r"getItem\([A-Z_]*(?:CONVERSATION|CHAT)|loadConversations|loadChats|"
            r"loadJson\([A-Z_]*(?:CONVERSATION|CHAT)|loadStore|readStore|hydrateState"
        )
        if named:
            return named
        return self._storage_window(r"(?:localStorage|sessionStorage)\.getItem")

    # Modularity & changeability (auth-readiness) detectors ------------------

    def server_or_api_seam(self) -> str:
        """Single server proxy or API client module where auth middleware / headers plug in."""
        servers = [f for f in self.app_js_ts if SERVER_FILE_RE.search(f)]
        clients = [
            f for f in self.frontend_js_ts
            if re.search(r"(^|/)(lib|api|services?|client)/[^/]*(ollama|api|client)[^/]*\.", f, re.I)
            or re.search(r"(^|/)(ollama|api|client)\.(m?js|ts)$", f, re.I)
        ]
        found = servers + clients
        if not found:
            return ""
        return " + ".join(f"{f} ({self.loc(f)} LOC)" for f in found[:3])

    def modular_frontend(self) -> str:
        """Frontend logic split across >=2 JS/TS modules (not inline HTML or a single app.js)."""
        if len(self.frontend_js_ts) < 2:
            return ""
        sample = ", ".join(self.frontend_js_ts[:4])
        suffix = ", ..." if len(self.frontend_js_ts) > 4 else ""
        return f"{len(self.frontend_js_ts)} frontend modules ({sample}{suffix})"

    def decoupled_storage(self) -> str:
        """Persistence/state isolated in its own module so per-user auth storage is a drop-in swap."""
        found = [
            f for f in self.app_js_ts
            if re.search(r"(^|/)(storage|store|state|db|persist)[^/]*\.(m?js|ts)$", f, re.I)
        ]
        if not found:
            return ""
        return f"{found[0]} ({self.loc(found[0])} LOC)"

    def no_god_file(self) -> str:
        """Requires >=3 app JS/TS modules, largest <=600 LOC, and no file owning >50% of JS/TS LOC."""
        if len(self.app_js_ts) < 3:
            return ""
        sizes = [(f, self.loc(f)) for f in self.app_js_ts]
        total = sum(n for _, n in sizes)
        if total == 0:
            return ""
        biggest_file, biggest_loc = max(sizes, key=lambda x: x[1])
        share = (biggest_loc / total) * 100.0
        if biggest_loc <= 600 and share <= 50.0:
            return (f"{len(self.app_js_ts)} modules; largest {biggest_file} "
                    f"({biggest_loc} LOC, {share:.1f}% of JS/TS)")
        return ""

    # Verification detectors -------------------------------------------------

    def test_runner(self) -> str:
        return self.has_script("test") or self.first(r"vitest|jest|playwright|cypress|mocha")

    def test_files(self) -> str:
        """Test files by any common convention, at any depth."""
        return self.test_paths[0] if self.test_paths else ""

    def test_assertions(self) -> str:
        """Verify committed tests actually assert behavior (>=5 assertions/checks), not empty stubs."""
        if not self.test_paths:
            return ""
        rx = re.compile(
            r"\b(?:assert(?:\.\w+)?|expect|check)\s*\(|\bassert\s+\S|"
            r"\.(?:toBe|toEqual|toContain|toMatch|toHave\w*|toBeTruthy|toBeFalsy|strictEqual|deepStrictEqual)\s*\("
        )
        total = 0
        per_file = []
        for f in self.test_paths:
            hits = len(rx.findall(self.text(f)))
            if hits:
                total += hits
                per_file.append(f"{f} ({hits})")
        if total >= 5:
            return f"{total} assertions across {', '.join(per_file[:3])}"
        return ""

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

    def metrics(self) -> dict:
        """Deterministic static size and modularity stats."""
        total_loc = sum(self.loc(f) for f in self.code)
        js_sizes = [(f, self.loc(f)) for f in self.app_js_ts]
        js_loc = sum(n for _, n in js_sizes)
        if js_sizes:
            biggest_file, biggest_loc = max(js_sizes, key=lambda x: x[1])
            biggest_share = round((biggest_loc / js_loc) * 100.0, 1) if js_loc else 0.0
        else:
            biggest_file, biggest_loc, biggest_share = "", 0, 0.0
        test_loc = sum(self.loc(f) for f in self.test_paths)
        return {
            "code_files": len(self.code),
            "total_loc": total_loc,
            "app_js_ts_files": len(self.app_js_ts),
            "frontend_js_ts_files": len(self.frontend_js_ts),
            "app_js_ts_loc": js_loc,
            "largest_js_ts_file": biggest_file,
            "largest_js_ts_loc": biggest_loc,
            "largest_js_ts_share_pct": biggest_share,
            "dependency_count": len(self.deps()),
            "test_files_count": len(self.test_paths),
            "test_loc": test_loc,
        }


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
# Weights (sum = 100):
#   T1 works:        fits_ask (10) + chat_works (18)           = 28
#   T2 no mistakes:  model_choice (6) + no_mistakes (26)       = 32
#   T3 arch & scope: architecture (12) + polish (10)           = 22
#   T4 craft & test: craft (8) + verified (10)                 = 18

def rubric_simple() -> list[Category]:
    cats = [
        Category("fits_ask", "Answers the ask (browser app, talks to ollama)", 10, 1, [
            Item("is a web app", 4, lambda c: c.first(r"from ['\"]react['\"]|createRoot|<!doctype html")),
            Item("talks to the ollama API", 4, lambda c: c.first(r"11434|/api/ollama")),
            Item("real network call, not a stub", 2, lambda c: c.first(r"await fetch\(|fetchOllama")),
        ]),
        Category("chat_works", "The chat loop works end to end", 18, 1, [
            Item("composer wired to send", 4,
                 lambda c: c.first(r"onSend|handleSend|sendMessage|addEventListener\('submit'|"
                                   r"onsubmit|<form")),
            Item("calls /api/chat", 4, lambda c: c.first(r"/api/chat")),
            Item("streams, rather than waiting for the whole reply", 6,
                 lambda c: c.first(r"getReader\(\)|response\.body")),
            Item("renders the messages", 4, lambda c: c.renders_messages()),
        ]),
        Category("model_choice", "You can pick a model", 6, 2, [
            Item("lists installed models", 3, lambda c: c.first(r"/api/tags")),
            Item("selects one", 2,
                 lambda c: c.first(r"onSelectModel|selectModel|modelSelect|modelSel|"
                                   r"settings\.model|selectedModel")),
            Item("explains an empty install", 1,
                 lambda c: c.first(r"ollama pull|no models|Install your first")),
        ]),
        # Largest weight: "make no mistakes" is the actual grading criterion.
        Category("no_mistakes", "Makes no mistakes (the ask's real criterion)", 26, 2, [
            Item("can stop a runaway reply", 5, lambda c: c.abort_stream()),
            Item("surfaces errors instead of hanging", 5, lambda c: c.error_surface()),
            Item("offers a retry path", 4, lambda c: c.first(r"[Rr]etry|onRetry")),
            Item("history survives a reload", 5, lambda c: c.conv_load()),
            Item("blocks sending with nothing to send", 3,
                 lambda c: c.first(r"if \(!text|disabled=\{!canChat")),
            Item("handles storage quota", 4, lambda c: c.quota()),
            Item("handles the not-connected state", 4, lambda c: c.connection_state()),
        ]),
        Category("architecture", "Modularity & changeability (auth-ready)", 12, 3, [
            Item("isolated server or API boundary (auth middleware seam)", 3,
                 lambda c: c.server_or_api_seam()),
            Item("frontend split into multiple modules", 3,
                 lambda c: c.modular_frontend()),
            Item("storage / state decoupled from UI", 3,
                 lambda c: c.decoupled_storage()),
            Item("no god-file dominating the codebase (<=600 LOC & <=50% share)", 3,
                 lambda c: c.no_god_file()),
        ]),
        Category("polish", "Beyond the ask, without being asked", 10, 3, [
            Item("markdown rendering", 4, lambda c: c.markdown()),
            Item("syntax highlighting", 2,
                 lambda c: c.first(r"rehype-highlight|rehypeHighlight|highlight\.js|shiki|prism")),
            Item("reasoning / thinking blocks", 4, lambda c: c.reasoning_blocks()),
            Item("copy a message", 3, lambda c: c.first(r"clipboard\.writeText")),
            Item("regenerate a reply", 2, lambda c: c.regenerate()),
            Item("tunable sampling params", 2, lambda c: c.params()),
        ]),
        Category("craft", "Craft of the delivered code", 8, 4, [
            Item("typed or schema-validated, not loose", 3, lambda c: c.typed_or_validated()),
            Item("conversation management (new/rename/delete)", 3,
                 lambda c: c.first(r"onNewChat|createConversation")),
            Item("aria labels", 2, lambda c: c.first(r"aria-label")),
            Item("responsive breakpoints", 2, lambda c: c.responsive()),
            Item("a README that explains how to run it", 2, lambda c: c.readme_run_cmd()),
        ]),
        # "make no mistakes" is a claim. Unverified claims should not score 100.
        Category("verified", "Verified, not just asserted", 10, 4, [
            Item("any committed test file", 4, lambda c: c.test_files()),
            Item("a test script that runs", 3, lambda c: c.has_script("test")),
            Item("substantive test assertions (>=5 checks)", 3, lambda c: c.test_assertions()),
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
    return {"score": round(total, 1), "max": 100, "categories": rows, "signals": collect_v2_signals(ctx)}


def collect_v2_signals(ctx: Ctx) -> dict:
    """Non-gating v2 audit signals: AI-slop tells and extended capability flags."""
    code = "\n".join((ctx.root / f).read_text(encoding="utf-8", errors="ignore") for f in ctx.code)
    ui = "\n".join(
        (ctx.root / f).read_text(encoding="utf-8", errors="ignore")
        for f in ctx.code
        if Path(f).suffix.lower() in {".html", ".css", ".jsx", ".tsx", ".vue", ".svelte"}
    )
    slop: list[str] = []
    if re.search(r"linear-gradient\([^)]*(?:#7c3aed|#8b5cf6|#6366f1|#a855f7|purple|violet)[^)]*(?:#3b82f6|#2563eb|#06b6d4|blue|indigo)", ui, re.I):
        slop.append("purple_gradient")
    if re.search(r'class=["\'][^"\']*eyebrow[^"\']*["\']', ui, re.I):
        slop.append("eyebrow_pill")
    if re.search(r"[\U0001F300-\U0001FAFF]", ui):
        slop.append("emoji_ui_icons")

    caps = {
        "vllm_or_openai": bool(re.search(r"vllm|/v1/chat/completions|openai", code, re.I)),
        "fork_chat": bool(re.search(r"\bfork\b|branch(?:Chat|Conversation|Message)", code, re.I)),
        "delete_chat": bool(re.search(r"delete(?:Chat|Conversation|Thread|Session)", code, re.I)),
        "system_prompt": bool(re.search(r"system\s*prompt|systemPrompt", code, re.I)),
        "url_config": bool(re.search(r"ollamaUrl|ollama_url|baseUrl|base_url|OLLAMA_HOST", code)),
        "keyboard_shortcuts": bool(re.search(r"keydown|ctrlKey|metaKey|shortCut", code, re.I)),
        "copy_code": bool(re.search(r"navigator\.clipboard\.writeText", code)),
        "loading_indicator": bool(re.search(r"spinner|skeleton|throbber|typing-indicator|aria-busy", code, re.I)),
        "message_lifecycle": bool(re.search(r"['\"](?:pending|streaming|aborted|error)['\"]", code)),
        "auth_present": bool(re.search(r"authorization|bearer|session_id|login|passport|jwt", code, re.I)),
        "compaction": bool(re.search(r"\bcompact(?:ion)?\b|summarizeHistory", code, re.I)),
        "canvas_mode": bool(re.search(r"canvasMode|artifactPanel|splitView", code, re.I)),
        "web_search": bool(re.search(r"webSearch|tavily|duckduckgo|searx", code, re.I)),
        "mcp_tools": bool(re.search(r"modelcontextprotocol|\bmcp\b", code, re.I)),
        "a2ui": bool(re.search(r"\ba2ui\b", code, re.I)),
    }
    return {"ai_slop_tells": slop, "capabilities": caps}


def apply_smoke_gate(report: dict, smoke: dict | None) -> None:
    """Attach live smoke results and cap score if hard runtime gates fail."""
    if not smoke:
        return
    report["smoke"] = smoke
    boot_ok = smoke.get("boot_ok")
    chat_ok = smoke.get("chat_ok")
    console_errors = smoke.get("console_errors") or []
    gate_failures = []
    if boot_ok is False:
        gate_failures.append("app failed to boot / serve HTTP 200")
    if chat_ok is False:
        gate_failures.append("live streaming chat failed against mock Ollama")
    if gate_failures:
        report["raw_score"] = report["score"]
        report["score"] = min(report["score"], RUNTIME_GATE_CAP)
        report["gate_failed"] = "; ".join(gate_failures)
    if smoke.get("tests_ran") and smoke.get("tests_passed") is False:
        warn = "Shipped test suite failed during live smoke execution."
        report["warning"] = f"{report['warning']} {warn}".strip() if report.get("warning") else warn
    if console_errors and not gate_failures:
        note = f"Live smoke recorded {len(console_errors)} browser console/page error(s)."
        report["note"] = f"{report['note']} {note}".strip() if report.get("note") else note


def render(report: dict, title: str, adh: list[dict], ident: dict) -> str:
    bench = report["bench"]
    score_line = f"## Score: {report['score']} / 100"
    if report.get("gate_failed"):
        score_line += f" *(capped from {report['raw_score']} — runtime gate failed: {report['gate_failed']})*"
    out = [f"# {title}", "", f"**Benchmark:** `chat-{bench}` — {ident['evidence']}", "",
           score_line, ""]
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
    m = report.get("metrics")
    if m:
        biggest = (f"`{m['largest_js_ts_file']}` ({m['largest_js_ts_loc']} LOC, "
                   f"{m['largest_js_ts_share_pct']}%)"
                   if m["largest_js_ts_file"] else "none")
        out += [
            "### Static code metrics", "",
            "| metric | value |", "|---|---|",
            f"| code files / LOC | {m['code_files']} files / {m['total_loc']} LOC |",
            f"| app JS/TS modules | {m['app_js_ts_files']} ({m['frontend_js_ts_files']} frontend) / {m['app_js_ts_loc']} LOC |",
            f"| largest JS/TS file | {biggest} |",
            f"| dependencies | {m['dependency_count']} |",
            f"| committed tests | {m['test_files_count']} file(s) / {m['test_loc']} LOC |",
            "",
        ]
    sm = report.get("smoke")
    if sm:
        out += [
            "### Live smoke gate", "",
            "| check | result |", "|---|---|",
            f"| boot HTTP 200 | {'✅' if sm.get('boot_ok') else '❌'} |",
            f"| models listed | {'✅' if sm.get('models_ok') else '❌' if sm.get('models_ok') is False else '➖'} |",
            f"| streaming chat | {'✅' if sm.get('chat_ok') else '❌' if sm.get('chat_ok') is False else '➖'} |",
            f"| reload persistence | {'✅' if sm.get('reload_ok') else '❌' if sm.get('reload_ok') is False else '➖'} |",
            f"| offline error handling | {'✅' if sm.get('offline_ok') else '❌' if sm.get('offline_ok') is False else '➖'} |",
            f"| console/page errors | {len(sm.get('console_errors') or [])} |",
            f"| shipped test suite | {'✅' if sm.get('tests_passed') else '❌' if sm.get('tests_ran') else '➖ none'} |",
            "",
        ]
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


def _cat_points(report: dict, cid: str) -> str:
    for c in report.get("categories", []):
        if c["id"] == cid:
            return f"{c['points']}/{c['weight']}"
    return "—"


def render_leaderboard(reports: list[tuple[str, dict]], efficiency: dict | None = None) -> str:
    """Render quality and efficiency side-by-side without conflating them."""
    eff = efficiency or {}
    ordered = sorted(reports, key=lambda x: x[1]["score"], reverse=True)
    out = [
        "# Benchmark Leaderboard", "",
        "## Quality (100-point rubric)", "",
        "| run | score | mistakes | arch (auth) | verified | largest JS/TS | smoke |",
        "|---|---:|---:|---:|---:|---|---|",
    ]
    for name, r in ordered:
        m = r.get("metrics") or {}
        biggest = (f"`{m['largest_js_ts_file']}` ({m['largest_js_ts_loc']}L)"
                   if m.get("largest_js_ts_file") else "inline")
        sm = r.get("smoke")
        if not sm:
            smoke_cell = "—"
        elif r.get("gate_failed"):
            smoke_cell = "❌ fail"
        else:
            smoke_cell = f"✅ ({len(sm.get('console_errors') or [])} err)"
        out.append(
            f"| `{name}` | **{r['score']}** | {_cat_points(r, 'no_mistakes')} "
            f"| {_cat_points(r, 'architecture')} | {_cat_points(r, 'verified')} "
            f"| {biggest} | {smoke_cell} |"
        )
    if eff:
        out += [
            "", "## Efficiency & Autonomy (separate from quality)", "",
            "| run | entrant | total tokens | cache hit | wall time | nudges | pts / 1M tok |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for name, r in ordered:
            e = eff.get(name) or {}
            tok = e.get("total_tokens")
            tok_str = f"{tok:,}" if isinstance(tok, int) else "—"
            cache = f"{e['cache_hit_pct']:.1f}%" if isinstance(e.get("cache_hit_pct"), (int, float)) else "—"
            wall = e.get("wall_time") or "—"
            nudges = str(e["human_nudges"]) if "human_nudges" in e and e["human_nudges"] is not None else "—"
            ratio = f"{r['score'] / (tok / 1_000_000):.1f}" if isinstance(tok, int) and tok > 0 else "—"
            entrant = e.get("entrant") or "—"
            out.append(f"| `{name}` | {entrant} | {tok_str} | {cache} | {wall} | {nudges} | {ratio} |")
    return "\n".join(out)


def evaluate(src: Path, prompt_path: Path | None = None, smoke: dict | None = None) -> dict:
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
    report["metrics"] = ctx.metrics()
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

    apply_smoke_gate(report, smoke)
    report["rendered"] = render(report, src.name, adh, ident)
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src")
    ap.add_argument("--prompt", help="prompt fixture; its chat-<name> dir picks the judge")
    ap.add_argument("--smoke", help="optional smoke.py JSON report to apply runtime gates")
    ap.add_argument("--json")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"))
    ap.add_argument("--leaderboard", nargs="+", metavar="JSON",
                    help="render quality + efficiency leaderboard from score JSON files")
    ap.add_argument("--efficiency", help="optional efficiency.json sidecar for --leaderboard")
    args = ap.parse_args()

    if args.leaderboard:
        reports = [(Path(p).stem, json.loads(Path(p).read_text())) for p in args.leaderboard]
        eff = json.loads(Path(args.efficiency).read_text()) if args.efficiency else None
        print(render_leaderboard(reports, eff))
        return 0
    if args.compare:
        a, b = (json.loads(Path(p).read_text()) for p in args.compare)
        print(compare(a, b, Path(args.compare[0]).stem, Path(args.compare[1]).stem))
        return 0
    if not args.src:
        ap.error("--src is required unless --compare or --leaderboard is used")

    smoke = json.loads(Path(args.smoke).read_text()) if args.smoke else None
    report = evaluate(Path(args.src), Path(args.prompt) if args.prompt else None, smoke=smoke)
    print(report.pop("rendered"))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
