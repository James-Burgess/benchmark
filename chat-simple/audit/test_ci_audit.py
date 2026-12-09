"""Tests for the GitHub Actions CI entrypoint (ci_audit.py)."""

import subprocess
import tempfile
import unittest
from pathlib import Path

import ci_audit
from audit_rules import audit


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class CollectPRFromGitTests(unittest.TestCase):
    def test_collects_added_and_modified_files_from_branch_diff(self):
        repo = Path(tempfile.mkdtemp())
        _git(repo, "init", "-b", "master")
        _git(repo, "config", "user.email", "test@example.com")
        _git(repo, "config", "user.name", "Test")
        (repo / "README.md").write_text("# benchmark\n\n## History of runs:\n")
        (repo / "prompts" / "chat-simple").mkdir(parents=True)
        (repo / "prompts" / "chat-simple" / "prompt.txt").write_text("Create an app to chat my ollama on my browser.\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "base")

        _git(repo, "checkout", "-b", "feature-run")
        (repo / "chat-simple" / "audit").mkdir(parents=True)
        (repo / "chat-simple" / "audit" / "note.md").write_text("hello\n")
        (repo / ".github" / "workflows").mkdir(parents=True)
        (repo / ".github" / "workflows" / "benchmark-audit.yml").write_text("name: Benchmark Audit\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "add workflow")

        pr = ci_audit.collect_pr_from_git(repo, base_ref="master", head_ref="HEAD", number=7, title="audit ci")
        self.assertEqual(pr.number, 7)
        self.assertIn(".github/workflows/benchmark-audit.yml", pr.changed_paths())
        report = audit(pr)
        self.assertEqual(report["verdict"], "APPROVE")


class CommentAndDispatchTests(unittest.TestCase):
    def test_render_ci_comment_includes_metrics_smoke_and_openhands_hint(self):
        report = {
            "pr": 12,
            "title": "beam run 2",
            "verdict": "APPROVE",
            "findings": [
                {"id": "B1", "severity": "P1", "title": "Scope", "status": "pass", "evidence": []},
            ],
            "scores": [
                {
                    "result_dir": "yaah-beam-free-02",
                    "score": 58.9,
                    "categories": [
                        {"tier": 1, "name": "Answers the ask", "points": 10.0, "weight": 10},
                        {"tier": 3, "name": "Modularity & changeability (auth-ready)", "points": 3.0, "weight": 12},
                    ],
                    "metrics": {
                        "code_files": 4,
                        "total_loc": 829,
                        "app_js_ts_files": 2,
                        "frontend_js_ts_files": 1,
                        "largest_js_ts_file": "public/app.js",
                        "largest_js_ts_loc": 462,
                        "largest_js_ts_share_pct": 78.8,
                        "dependency_count": 0,
                        "test_files_count": 0,
                        "test_loc": 0,
                    },
                    "smoke": {
                        "boot_ok": True,
                        "models_ok": True,
                        "chat_ok": True,
                        "reload_ok": False,
                        "offline_ok": True,
                        "console_errors": [],
                        "tests_ran": False,
                        "tests_passed": None,
                    },
                }
            ],
        }
        md = ci_audit.render_ci_comment(report)
        self.assertIn(ci_audit.COMMENT_MARKER, md)
        self.assertIn("yaah-beam-free-02", md)
        self.assertIn("58.9/100", md)
        self.assertIn("public/app.js", md)
        self.assertIn("Live mock-Ollama smoke", md)
        self.assertIn("openhands:auth-test", md)

    def test_openhands_dispatch_auth_test_mentions_handle_and_targets(self):
        msg = ci_audit.build_openhands_dispatch("auth-test", ["yaah-beam-free-02"], mention="@openhands")
        self.assertTrue(msg.startswith("@openhands "))
        self.assertIn("Stage 2 Auth Mutation Test", msg)
        self.assertIn("`results/yaah-beam-free-02/`", msg)

    def test_openhands_dispatch_deep_review(self):
        msg = ci_audit.build_openhands_dispatch("deep-review", ["agy-hydrogen-low-01"], mention="@openhands")
        self.assertIn("Stage 2 Deep Architectural & UX Review", msg)
        self.assertIn("`results/agy-hydrogen-low-01/`", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
