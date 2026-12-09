"""End-to-end tests for the tag audit, against real local git repositories."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tag_audit


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class FakeGitHub:
    """Stands in for the REST client: tags, commit->PR, and comment posting."""

    repo = "owner/benchmark"
    token = "ghp_" + "faketokenfortests0000000000000000"

    def __init__(self, tags, pr_by_commit, comments=None):
        self._tags = tags
        self._pr = pr_by_commit
        self.comments = comments if comments is not None else []
        self.paths_requested = []

    def pages(self, path):
        self.paths_requested.append(path)
        if "/tags" in path:
            return [{"name": n, "sha": s, "commit": {"sha": c}} for n, s, c in self._tags]
        return []

    def json(self, path):
        self.paths_requested.append(path)
        for sha, number in self._pr.items():
            if sha in path:
                return [{"number": number, "state": "open"}]
        return []

    def upsert_comment(self, number, body, marker=None):
        self.comments.append({"number": number, "body": body, "marker": marker})
        return "created"


class TagRepoCase(unittest.TestCase):
    """Builds a real repo containing the shipped tooling, then a tag."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "benchmark"
        self.repo.mkdir()
        # the tagged tree must contain the shipped tooling at chat-simple/audit/,
        # whatever layout this test file itself lives in
        (self.repo / "chat-simple").mkdir()
        os.symlink(Path(__file__).parent, self.repo / "chat-simple" / "audit")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class CloneAtTests(TagRepoCase):
    def test_clone_checks_out_the_tagged_commit_only(self):
        git("init", "-q", cwd=self.repo)
        git("config", "user.email", "t@example.com", cwd=self.repo)
        git("config", "user.name", "t", cwd=self.repo)
        (self.repo / "file.txt").write_text("tagged\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-qm", "first", cwd=self.repo)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo,
                             capture_output=True, text=True).stdout.strip()

        work = tag_audit.clone_at(str(self.repo), "", sha, self.tmp / "out")
        self.assertTrue((work / "file.txt").exists())
        # shallow: exactly one commit, so history is not pulled over the wire
        count = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=work,
                               capture_output=True, text=True).stdout.strip()
        self.assertEqual(count, "1")

    def test_token_is_never_echoed_in_git_errors(self):
        with self.assertRaises(RuntimeError) as caught:
            tag_audit.clone_at("/nonexistent/repo", "ghp_secretvalue123", "abc", self.tmp / "x")
        self.assertNotIn("ghp_secretvalue123", str(caught.exception))

    def test_scrub_replaces_a_token_that_did_get_echoed(self):
        self.assertEqual(tag_audit._scrub("url=ghp_x/repo", "ghp_x"), "url=***/repo")
        self.assertEqual(tag_audit._scrub("nothing here", ""), "nothing here")

    def test_verdict_failure_detail_is_included(self):
        report = {"tag": "v1", "commit": "abc1234", "pr": 1,
                  "checks": [{"cmd": "false", "ok": False, "exit": 1, "detail": "boom"}],
                  "scores": [], "ok": False}
        body = tag_audit.render(report)
        self.assertIn("tooling failed", body)
        self.assertIn("boom", body)
        self.assertIn(tag_audit.COMMENT_MARKER, body)

    def test_render_passes_when_all_checks_pass(self):
        report = {"tag": "v1", "commit": "abc1234", "pr": 1,
                  "checks": [{"cmd": "true", "ok": True, "exit": 0, "detail": ""}],
                  "scores": [{"run": "r1", "ok": True, "score": 88.2, "bench": "simple"}],
                  "ok": True}
        body = tag_audit.render(report)
        self.assertIn("tooling passed", body)
        self.assertIn("88.2", body)
        self.assertNotIn("Failure output", body)


class TagPollingTests(TagRepoCase):
    def test_skips_tag_not_on_an_open_pr(self):
        gh = FakeGitHub([("v1", "t1", "c1")], {})
        posted = []
        code = tag_audit.run({"post_comments": True}, gh,
                             kv_get=lambda k: None, kv_set=lambda k, v: posted.append(k))
        self.assertEqual(code, 0)
        self.assertEqual(gh.comments, [])
        self.assertEqual(posted, [])

    def test_audits_once_then_skips_via_kv(self):
        gh = FakeGitHub([("v1", "t1", "c1")], {"c1": 7})
        store = {}

        def kv_get(k):
            return store.get(k)

        def kv_set(k, v):
            store[k] = v

        calls = []
        original = tag_audit.audit_tag

        def fake_audit(g, tag, tmp, prompt=None):
            calls.append(tag.name)
            return {"tag": tag.name, "commit": "c1", "pr": 7,
                    "checks": [], "scores": [], "ok": True}

        tag_audit.audit_tag = fake_audit
        try:
            tag_audit.run({"post_comments": True}, gh, kv_get, kv_set)
            tag_audit.run({"post_comments": True}, gh, kv_get, kv_set)
        finally:
            tag_audit.audit_tag = original

        self.assertEqual(calls, ["v1"])
        self.assertEqual(len(gh.comments), 1)
        self.assertIn("tag/", next(iter(store)))

    def test_no_tags_is_not_an_error(self):
        gh = FakeGitHub([], {})
        self.assertEqual(tag_audit.run({}, gh, lambda k: None, lambda k, v: None), 0)


class ShippedToolchainTests(TagRepoCase):
    """The tagged checkout must actually score with the repo's own scorecard."""

    def test_scorecard_runs_inside_the_checkout(self):
        run_dir = self.repo / "results" / "demo"
        (run_dir / "public").mkdir(parents=True)
        (run_dir / "package.json").write_text(json.dumps({"name": "x"}))
        (run_dir / "public" / "index.html").write_text("<html></html>")
        (run_dir / "server.js").write_text("console.log(1)\n")
        (self.repo / "prompts" / "chat-simple").mkdir(parents=True)
        (self.repo / "prompts" / "chat-simple" / "prompt.txt").write_text(
            "Build a browser chat app that talks to ollama.\n")

        scored = tag_audit.score_runs(self.repo, self.tmp / "o", None)
        self.assertEqual([s["run"] for s in scored], ["demo"])
        self.assertTrue(scored[0]["ok"], scored[0].get("detail"))
        self.assertIsNotNone(scored[0].get("score"))


class MissingToolingTests(unittest.TestCase):
    def test_tag_without_the_audit_tooling_explains_itself(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = tmp / "benchmark"
        (repo / "results" / "demo").mkdir(parents=True)
        scored = tag_audit.score_runs(repo, tmp / "o", None)
        self.assertFalse(scored[0]["ok"])
        self.assertIn("absent from the tagged tree", scored[0]["detail"][0])
        body = tag_audit.render({"tag": "v1", "commit": "abc", "pr": 1, "checks": [],
                                 "scores": scored, "ok": True})
        self.assertIn("absent from the tagged tree", body)


if __name__ == "__main__":
    unittest.main()
