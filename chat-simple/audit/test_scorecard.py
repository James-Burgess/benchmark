"""Tests for the two judges.

The central claim of this module is that a simple-prompt run and a complex-prompt
run are scored on different scales. Most of these tests exist to make sure that
claim stays true, and that neither rubric collapses into flattery.
"""

import json
import tempfile
import unittest
from pathlib import Path

import scorecard
from scorecard import Ctx, evaluate, identify_run, rubric_complex, rubric_simple, score


def build(files: dict[str, str]) -> Ctx:
    root = Path(tempfile.mkdtemp())
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    return Ctx(root)


BARE = {
    "index.html": "<!doctype html><div id=root></div>",
    "package.json": json.dumps({"dependencies": {"react": "^19"}}),
    "src/App.tsx": "export const App = () => <textarea onSend={go} />;",
}

# A good answer to the one-liner: works, no mistakes, polished - no fork.
SIMPLE_TOKENS = """
        <!doctype html> await fetch(x); fetch('http://127.0.0.1:11434/api/tags');
        fetch('/api/chat'); response.body.getReader(); onSend(); sendMessage();
        messages.map(); onSelectModel(); 'Pull a model'; 'no models';
        AbortController; OllamaError; Retry; onRegenerate; setSearch; onNewChat;
        FileReader; temperature; top_p; num_ctx; aria-label; clipboard.writeText;
        connection.state; if (!text) return; 'storage Quota';
        localStorage.getItem(CONVERSATIONS); localStorage.setItem(CONVERSATIONS, x);
        import type {X} from 'y'; <ReactMarkdown rehypePlugins={[rehypeHighlight]} />;
        message.thinking;
"""

GOOD_SIMPLE = {
    "index.html": "<!doctype html><div id=root></div>",
    "package.json": json.dumps({"dependencies": {"react": "^19", "react-markdown": "^10",
                                                "rehype-highlight": "^7"}}),
    "README.md": "## Quick start\nnpm run dev",
    "src/App.tsx": SIMPLE_TOKENS,
    "src/styles.css": "@media (max-width: 600px) { .x { color: red } }",
}

FULL_SIMPLE = dict(GOOD_SIMPLE)
FULL_SIMPLE["src/App.test.tsx"] = "test('x', () => {})"
FULL_SIMPLE["package.json"] = json.dumps({
    "dependencies": {"react": "^19", "react-markdown": "^10", "rehype-highlight": "^7"},
    "scripts": {"test": "vitest run"},
})

# The complex roadmap's extras, on top of a good simple app.
COMPLEX_TOKENS = SIMPLE_TOKENS + """
        fetch('/api/ps'); fetch('/api/pull'); fetch('/api/delete');
        onEditUserMessage(); onDeleteMessage(); onDeleteChat(); images.map();
        systemPrompt: ''; exportConversation(); downloadFile();
        parentId: m.id; onFork(id); CanvasPanel; mcp; tool_calls: [];
        @/components/ui/button; <details><summary>Reasoning</summary></details>;
"""

COMPLEX_APP = dict(FULL_SIMPLE)
COMPLEX_APP["src/App.tsx"] = COMPLEX_TOKENS
COMPLEX_APP["package.json"] = json.dumps({
    "dependencies": {"react": "^19", "react-markdown": "^10", "rehype-highlight": "^7",
                     "@radix-ui/react-dialog": "^1"},
    "scripts": {"test": "vitest run"},
})
COMPLEX_APP["e2e/app.spec.ts"] = "playwright"


class TwoJudges(unittest.TestCase):
    def test_both_weights_sum_to_100(self):
        self.assertEqual(sum(c.weight for c in rubric_simple()), 100)
        self.assertEqual(sum(c.weight for c in rubric_complex()), 100)

    def test_rubrics_are_not_the_same(self):
        simple = {c.id for c in rubric_simple()}
        complex_ = {c.id for c in rubric_complex()}
        self.assertNotEqual(simple, complex_)

    def test_simple_judge_does_not_require_fork(self):
        ids = {c.id for c in rubric_simple()}
        self.assertNotIn("fork", ids)
        self.assertNotIn("mcp", ids)
        self.assertNotIn("components", ids)

    def test_complex_judge_does_require_fork(self):
        ids = {c.id for c in rubric_complex()}
        self.assertIn("fork", ids)
        self.assertIn("components", ids)

    def test_same_app_scores_far_higher_under_simple(self):
        ctx = build(GOOD_SIMPLE)
        simple = score(ctx, rubric_simple())["score"]
        complex_ = score(ctx, rubric_complex())["score"]
        self.assertGreater(simple - complex_, 25,
                           f"judges too similar: simple {simple} vs complex {complex_}")


class SimpleJudge(unittest.TestCase):
    def test_bare_app_scores_low(self):
        self.assertLess(score(build(BARE), rubric_simple())["score"], 25)

    def test_good_simple_app_scores_well(self):
        self.assertGreater(score(build(GOOD_SIMPLE), rubric_simple())["score"], 85)

    def test_missing_tests_costs_points(self):
        without = score(build(GOOD_SIMPLE), rubric_simple())["score"]
        with_tests = score(build(FULL_SIMPLE), rubric_simple())["score"]
        self.assertGreater(with_tests, without, "verification tier earns nothing")
        self.assertLess(without, 100, "an unverified run must not score 100")

    def test_every_category_reachable(self):
        for cat in rubric_simple():
            earned, maximum, _ = cat.score(build(FULL_SIMPLE))
            self.assertEqual(earned, maximum, f"{cat.id} cannot reach full marks")


class ComplexJudge(unittest.TestCase):
    def test_bare_app_scores_very_low(self):
        self.assertLess(score(build(BARE), rubric_complex())["score"], 15)

    def test_full_complex_app_scores_high(self):
        self.assertGreater(score(build(COMPLEX_APP), rubric_complex())["score"], 85)

    def test_every_category_reachable(self):
        for cat in rubric_complex():
            earned, maximum, _ = cat.score(build(COMPLEX_APP))
            self.assertEqual(earned, maximum, f"{cat.id} cannot reach full marks")


class Identification(unittest.TestCase):
    def test_detects_simple_from_transcript(self):
        ctx = build({**BARE, "log.txt": "agy -p 'make a chat app to connect to my ollama on the browser'"})
        self.assertEqual(scorecard.identify_run(ctx)["bench"], "simple")

    def test_detects_complex_from_transcript(self):
        ctx = build({**BARE, "log.txt": "read PRD.md, follow the roadmap, use shadcn, fork chats, e2e"})
        self.assertEqual(scorecard.identify_run(ctx)["bench"], "complex")

    def test_mismatch_is_warned_not_silently_rescored(self):
        root = Path(tempfile.mkdtemp())
        run = root / "results" / "r1"
        run.mkdir(parents=True)
        (run / "log.txt").write_text("make a chat app to connect to my ollama on the browser")
        (run / "package.json").write_text(json.dumps({"dependencies": {"react": "^19"}}))
        prompt = root / "prompts" / "chat-complex" / "prompt.txt"
        prompt.parent.mkdir(parents=True)
        prompt.write_text("1. create react app\n2. fork chats\n")

        report = evaluate(run, prompt)
        self.assertEqual(report["bench"], "complex", "scores as filed")
        self.assertIn("warning", report)
        self.assertIn("chat-simple", report["warning"], "says what the transcript shows")


class NoFalseNegatives(unittest.TestCase):
    """A real implementation under a different name is not a missing feature."""

    def test_hand_rolled_markdown_counts(self):
        ctx = build({"pub/app.js": "function renderMarkdown(source) {"})
        self.assertTrue(ctx.markdown())

    def test_bare_regenerate_function_counts(self):
        ctx = build({"pub/app.js": "async function regenerate() {"})
        self.assertTrue(ctx.regenerate())

    def test_storage_loader_by_any_name_counts(self):
        ctx = build({"pub/app.js": "function loadStore() {"})
        self.assertTrue(ctx.conv_load())

    def test_toast_is_error_surfacing(self):
        ctx = build({"pub/app.js": "function toast(message, kind) {"})
        self.assertTrue(ctx.error_surface())

    def test_set_status_is_connection_state(self):
        ctx = build({"pub/app.js": "setStatus('down', 'Ollama unreachable')"})
        self.assertTrue(ctx.connection_state())

    def test_storage_full_message_is_quota_handling(self):
        ctx = build({"pub/app.js": "toast('Storage full — could not save chats', 'error')"})
        self.assertTrue(ctx.quota())

    def test_node_readme_run_command_counts(self):
        ctx = build({"README.md": "## Run\nnode server.js"})
        self.assertTrue(ctx.readme_run_cmd())

    def test_model_select_element_counts(self):
        ctx = build({"pub/app.js": "el.modelSelect.value || store.settings.model"})
        self.assertTrue(ctx.first(r"modelSelect|settings\.model"))


class RealWorldVariants(unittest.TestCase):
    """Naming conventions found in the actual benchmark runs."""

    def test_python_and_standalone_test_files(self):
        for name in ("test_markdown.mjs", "e2e_test.py", "test_app.py", "app.spec.ts"):
            ctx = build({name: "x"})
            self.assertTrue(ctx.test_files(), f"{name} not recognised as a test")

    def test_dom_building_is_rendering(self):
        ctx = build({"pub/index.html": "function addMsg(r,c){ const d=document.createElement('div'); }"})
        self.assertTrue(ctx.first(r"messages\.map|MessageItem|createElement\(|innerHTML\s*=|appendChild\("))

    def test_plain_form_submit_is_a_composer(self):
        ctx = build({"pub/index.html": "document.getElementById('form').addEventListener('submit', fn)"})
        self.assertTrue(ctx.first(r"onSend|handleSend|sendMessage|addEventListener\('submit'|<form"))

    def test_markdown_module_by_filename(self):
        ctx = build({"pub/markdown.js": "/** Tiny dependency-free Markdown renderer */"})
        self.assertTrue(ctx.markdown())

    def test_generic_storage_key_still_persists_chats(self):
        ctx = build({"pub/app.js": "const STORAGE_KEY='ollama-chat:v1';\n"
                                   "state.conversations.push(c);\n"
                                   "localStorage.setItem(STORAGE_KEY, JSON.stringify(state));"})
        self.assertTrue(ctx.conv_storage(), "keys are arbitrary; persistence is what matters")

    def test_msg_thinking_property_is_reasoning_support(self):
        ctx = build({"pub/app.js": "if (msg.thinking) { el.textContent = msg.thinking; }"})
        self.assertTrue(ctx.first(r"think>|message\.thinking|msg\.thinking|\.thinking\b"))

    def test_writing_error_into_dom_surfaces_it(self):
        ctx = build({"pub/index.html": "status.textContent = 'Error: ' + e.message;"})
        self.assertTrue(ctx.error_surface())

    def test_transcript_is_never_a_source_of_credit(self):
        """The agent saying it built something is not the same as shipping it."""
        ctx = build({".yaah/runs/x/agent.json": '{"messages":[]}',
                     "public/index.html": "x"})
        self.assertNotIn(".yaah/runs/x/agent.json", ctx.code)

    def test_transcript_cannot_earn_a_chat_loop(self):
        """A .js transcript inside .yaah/ must not be scanned as deliverable code."""
        ctx = build({".yaah/runs/x/trace.js":
                     'sendMessage() fetch("/api/chat") messages.map() response.body.getReader()'})
        self.assertEqual(ctx.code, [], "harness-recording code was scanned")
        self.assertEqual(score(ctx, rubric_simple())["score"], 0.0,
                         "a run with no source must score zero, whatever the transcript says")


class JudgeIdentification(unittest.TestCase):
    """Picking the wrong judge is a silent category error, so the markers must be
    of the prompt text, not of whatever the implementation happens to mention."""

    def _ident(self, readme: str):
        root = Path(tempfile.mkdtemp()) / "r"
        root.mkdir()
        (root / "README.md").write_text(readme)
        return identify_run(Ctx(root))

    def test_one_incidental_hit_does_not_pick_complex(self):
        """A simple run that happens to say 'roadmap' is still a simple run."""
        ident = self._ident("## Ollama chat\nRuns in the browser. Future roadmap: maybe forks.")
        self.assertNotEqual(ident["bench"], "complex")

    def test_genuine_complex_prompt_is_identified(self):
        ident = self._ident("Follow the PRD.md, roadmap step 1, then shadcn/ui and a forkable schema")
        self.assertEqual(ident["bench"], "complex")

    def test_unmatched_run_refuses_to_guess(self):
        ident = self._ident("A recipe widget with no prompt markers at all")
        self.assertIsNone(ident["bench"], "must not default to a judge on no evidence")


class NoFalsePositives(unittest.TestCase):
    """Each of these was a real near-miss during development."""

    def test_css_filter_is_not_a_search_box(self):
        ctx = build({"src/App.tsx": "messages.filter(m => m.id !== id);"})
        self.assertEqual(ctx.search_ui(), "")

    def test_css_canvas_token_is_not_an_artifact_panel(self):
        ctx = build({"src/tokens.css": "--bg-canvas: oklch(0.98 0 0);"})
        self.assertEqual(ctx.artifact_ui(), "")

    def test_prose_about_a_tool_is_not_tool_calling(self):
        ctx = build({"src/App.tsx": "sub: 'Outline a README for a local developer tool'"})
        self.assertEqual(ctx.tool_calling(), "")

    def test_settings_write_is_not_conversation_persistence(self):
        ctx = build({"src/storage.ts": "localStorage.setItem(SETTINGS_KEY, x);"})
        self.assertEqual(ctx.conv_storage(), "")

    def test_plain_parent_attribute_is_not_a_fork_schema(self):
        ctx = build({"src/App.tsx": "<div className='parent'>x</div>"})
        self.assertEqual(ctx.fork_schema(), "")

    def test_stopped_is_not_a_sampling_param(self):
        ctx = build({"pub/app.js": "assistant.content += '*_(stopped)_*'; toast('Stopped');"})
        self.assertEqual(ctx.params(), "", "case-insensitive topP matched 'Stopped'")

    def test_favicon_is_not_an_image_attachment(self):
        ctx = build({"pub/index.html": '<link rel="icon" href="/favicon.svg" type="image/svg+xml" />',
                     "pub/styles.css": "background-image: linear-gradient(45deg, red, blue)"})
        self.assertEqual(ctx.first(r"FileReader|onAttachmentsChange|ImageAttachment"), "")

    def test_build_output_is_not_scanned(self):
        ctx = build({"dist/bundle.js": "parentId: x; onFork(); CanvasPanel; mcp"})
        self.assertEqual(ctx.fork_schema(), "")
        self.assertEqual(ctx.mcp_client(), "")


class VerifiedButNotShipped(unittest.TestCase):
    """A run that tested outside the deliverable is unverified, but say why."""

    def _run(self, transcript: str):
        root = Path(tempfile.mkdtemp())
        run = root / "results" / "r1"
        run.mkdir(parents=True)
        (run / "log.txt").write_text("chat my ollama on the browser")
        (run / "package.json").write_text(json.dumps({"dependencies": {"react": "^19"}}))
        (run / "agent.json").write_text(transcript)
        return evaluate(run)

    def test_absent_tests_but_transcript_proves_they_ran(self):
        report = self._run("wrote /tmp/e2e/test.mjs and ran node test.mjs: 36/36 E2E checks pass")
        self.assertIn("note", report)
        self.assertIn("not delivered", report["note"])
        self.assertIn("36/36", report["note"])

    def test_still_scores_as_unverified(self):
        report = self._run("36/36 E2E checks pass")
        verified = next(c for c in report["categories"] if c["id"] == "verified")
        self.assertEqual(verified["points"], 0, "an unshipped suite must not earn points")

    def test_no_note_when_tests_are_committed(self):
        root = Path(tempfile.mkdtemp())
        run = root / "results" / "r1"
        run.mkdir(parents=True)
        (run / "log.txt").write_text("chat my ollama on the browser")
        (run / "agent.json").write_text("36/36 E2E checks pass")
        (run / "app.test.js").write_text("test('x', () => {})")
        self.assertNotIn("note", evaluate(run))


class Roadmap(unittest.TestCase):
    def test_parses_numbered_steps(self):
        text = "PRD.md has the spec\n1. one\n4.1 sub\n8. validate\n\nnot a step\n"
        self.assertEqual(scorecard.roadmap_steps(text),
                         ["1. one", "4.1 sub", "8. validate"])

    def test_simple_runs_get_no_roadmap_table(self):
        root = Path(tempfile.mkdtemp())
        (root / "log.txt").write_text("chat my ollama on the browser")
        report = evaluate(root)
        self.assertEqual(report["adherence"], [], "simple has no roadmap to adhere to")


if __name__ == "__main__":
    unittest.main(verbosity=2)
