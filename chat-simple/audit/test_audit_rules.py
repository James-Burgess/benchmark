"""Tests for the benchmark PR audit rules.

Each test builds a PR fixture in memory; no network. The "clean" fixture is as
important as the dirty ones: it is what stops the rules from drifting into
blocking every PR.
"""

import json
import unittest

from audit_rules import ADVISORY, BLOCKING, PullRequest, audit, verdict

CLEAN_README = """# benchmark

## Prompts for ai benchmarks


## History of runs:
- results/yaas-0001 — yaas harness, qwen3.5:4b, chat-simple
"""

CLEAN_PKG = json.dumps({
    "name": "ollama-chat",
    "scripts": {"start": "node server.js", "test": "node --test"},
})


def clean_pr(**overrides):
    files = [
        {"filename": "README.md", "status": "modified", "additions": 1, "deletions": 0},
        {"filename": "results/yaas-0001/package.json", "status": "added", "additions": 9, "deletions": 0},
        {"filename": "results/yaas-0001/server.js", "status": "added", "additions": 100, "deletions": 0},
        {"filename": "results/yaas-0001/README.md", "status": "added", "additions": 10, "deletions": 0},
        {"filename": "results/yaas-0001/log.txt", "status": "added", "additions": 5, "deletions": 0},
        {"filename": "results/yaas-0001/test/server.test.js", "status": "added", "additions": 20, "deletions": 0},
    ]
    contents = {
        "README.md": CLEAN_README,
        "results/yaas-0001/package.json": CLEAN_PKG,
        "results/yaas-0001/README.md": "Model: qwen3.5:4b via yaas\nTests pass locally.\n",
        "results/yaas-0001/log.txt": "❯ yaas run -p \"Create an app to chat my ollama on my browser\"\n"
                                     "> node --test\n# pass 6\n# fail 0\n",
        "results/yaas-0001/server.js": "import http from 'node:http';\n",
        "results/yaas-0001/test/server.test.js": "test('ok', () => {});\n",
    }
    kwargs = dict(number=2, title="yaas qwen3.5 chat-simple run", body="", files=files,
                  head_ref="yaas-0001", base_ref="master", contents=contents,
                  existing_on_base={"prompts/chat-simple/prompt.txt"}, readme_text=CLEAN_README)
    kwargs.update(overrides)
    return PullRequest(**kwargs)


def finding(report, fid):
    return next(f for f in report["findings"] if f["id"] == fid)


class CleanPR(unittest.TestCase):
    def test_clean_pr_approves(self):
        report = audit(clean_pr())
        failing = [f for f in report["findings"]
                   if f["status"] == "fail" and f["severity"] == BLOCKING]
        self.assertEqual(failing, [], f"unexpected blocking failures: {failing}")
        self.assertEqual(report["verdict"], "APPROVE",
                         json.dumps(report["findings"], indent=2))


class BlockingRules(unittest.TestCase):
    def test_audit_only_pr_is_allowed(self):
        """The rubric has to be fixable, so the audit dir is in scope."""
        pr = clean_pr(files=[{"filename": "chat-simple/audit/scorecard.py", "status": "modified",
                              "additions": 3, "deletions": 1},
                             {"filename": "chat-simple/audit/README.md", "status": "added",
                              "additions": 40, "deletions": 0},
                             {"filename": ".github/workflows/benchmark-audit.yml", "status": "added",
                              "additions": 80, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "B1")["status"], "pass")

    def test_run_scoped_rules_are_na_without_a_run(self):
        """An audit PR has no run; B2/A5 must not fail it for that."""
        pr = clean_pr(files=[{"filename": "chat-simple/audit/scorecard.py",
                              "status": "modified", "additions": 1, "deletions": 0}])
        r = audit(pr)
        self.assertEqual(finding(r, "B2")["status"], "na")
        self.assertEqual(finding(r, "A5")["status"], "na")
        self.assertNotEqual(r["verdict"], "BLOCK")

    def test_audit_dir_does_not_let_unrelated_paths_through(self):
        pr = clean_pr(files=[{"filename": "chat-simple/audit/scorecard.py", "status": "modified",
                              "additions": 3, "deletions": 1},
                             {"filename": "src/backdoor.js", "status": "added",
                              "additions": 1, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "B1")["status"], "fail")

    def test_prompt_edit_blocks(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "prompts/chat-simple/prompt.txt", "status": "modified",
             "additions": 1, "deletions": 1}])
        self.assertEqual(finding(audit(pr), "B1")["status"], "fail")

    def test_committed_harness_metadata_blocks(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "results/yaas-0001/.yaah/runs/r1/agent.json", "status": "added",
             "additions": 500, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "B4")["status"], "fail")

    def test_build_output_blocks(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "results/yaas-0001/dist/app.js", "status": "added",
             "additions": 900, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "B5")["status"], "fail")

    def test_tsbuildinfo_blocks(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "results/yaas-0001/tsconfig.tsbuildinfo", "status": "added",
             "additions": 1, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "B5")["status"], "fail")

    def test_deleting_fixture_blocks(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "prompts/chat-simple/prompt.txt", "status": "removed",
             "additions": 0, "deletions": 1}])
        self.assertEqual(finding(audit(pr), "B6")["status"], "fail")

    def test_secret_in_file_blocks(self):
        contents = dict(clean_pr().contents)
        contents["results/yaas-0001/server.js"] = 'const key = "' + 'sk-' + 'FAKEKEYnotarealkey0000";\n'
        self.assertEqual(finding(audit(clean_pr(contents=contents)), "B4")["status"], "fail")

    def test_result_outside_results_dir_blocks(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "results/yaas-0001-evil/x.js", "status": "added",
             "additions": 1, "deletions": 0}])
        # Still under results/, but with no identity evidence for that dir.
        self.assertEqual(finding(audit(pr), "B2")["status"], "fail")


class AdvisoryRules(unittest.TestCase):
    def test_missing_test_evidence_fails_a3(self):
        contents = {k: v for k, v in clean_pr().contents.items()
                    if not k.endswith("server.test.js")}
        contents["results/yaas-0001/package.json"] = json.dumps(
            {"name": "x", "scripts": {"start": "node server.js"}})
        pr = clean_pr(
            files=[f for f in clean_pr().files if not f["filename"].endswith("server.test.js")],
            contents=contents)
        self.assertEqual(finding(audit(pr), "A3")["status"], "fail")

    def test_typo_duplicate_fails_a4(self):
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "results/yaas-0001/.gitignore", "status": "added",
             "additions": 1, "deletions": 0},
            {"filename": "results/yaas-0001/.gitigonre", "status": "added",
             "additions": 1, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "A4")["status"], "fail")

    def test_sibling_files_are_not_duplicates(self):
        # tsconfig.json next to tsconfig.tsbuildinfo must not be flagged.
        pr = clean_pr(files=clean_pr().files + [
            {"filename": "results/yaas-0001/tsconfig.json", "status": "added",
             "additions": 5, "deletions": 0}])
        self.assertEqual(finding(audit(pr), "A4")["status"], "pass")

    def test_unindexed_run_fails_a6(self):
        pr = clean_pr(
            contents={**clean_pr().contents, "README.md": "# benchmark\n\n## History of runs:\n"},
            readme_text="# benchmark\n\n## History of runs:\n")
        self.assertEqual(finding(audit(pr), "A6")["status"], "fail")


class Verdicts(unittest.TestCase):
    def test_two_advisory_failures_request_changes(self):
        from audit_rules import Finding
        findings = [Finding("A2", ADVISORY, "x", "fail"), Finding("A4", ADVISORY, "y", "fail")]
        self.assertEqual(verdict(findings), "REQUEST_CHANGES")

    def test_one_advisory_failure_approves_with_notes(self):
        from audit_rules import Finding
        self.assertEqual(verdict([Finding("A2", ADVISORY, "x", "fail")]), "APPROVE_WITH_NOTES")

    def test_blocking_beats_advisory(self):
        from audit_rules import Finding
        findings = [Finding("B1", BLOCKING, "x", "fail"), Finding("A2", ADVISORY, "y", "pass")]
        self.assertEqual(verdict(findings), "BLOCK")


if __name__ == "__main__":
    unittest.main(verbosity=2)
