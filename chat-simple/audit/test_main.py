"""Tests for the automation entrypoint's GitHub client and comment rendering.

The write path is exercised against a real local HTTP server that records what
the client sent, so the request shapes (method, path, pagination, PATCH vs POST)
are verified without touching GitHub.
"""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import main


class Recorder(BaseHTTPRequestHandler):
    requests: list = []
    comments: list = []

    def log_message(self, *args):  # keep test output clean
        pass

    def _send(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _page(self):
        from urllib.parse import parse_qs, urlparse
        return int(parse_qs(urlparse(self.path).query).get("page", ["1"])[0])

    def do_GET(self):  # noqa: N802 - http.server API
        Recorder.requests.append(("GET", self.path))
        if "/issues/1/comments" in self.path:
            self._send(Recorder.comments if self._page() == 1 else [])
        elif "/pulls/1/files" in self.path:
            page = self._page()
            self._send([{"filename": f"f{i}.js", "status": "added"} for i in range(100)]
                       if page == 1 else [{"filename": "last.js", "status": "added"}])
        else:
            self._send({})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        Recorder.requests.append(("POST", self.path, self.rfile.read(length).decode()))
        self._send({"id": 99}, status=201)

    def do_PATCH(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        Recorder.requests.append(("PATCH", self.path, self.rfile.read(length).decode()))
        self._send({"id": 99})


class GitHubClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Recorder)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Recorder.requests = []
        Recorder.comments = []
        main.GITHUB_API = self.base
        self.gh = main.GitHub("token", "owner/repo")

    def test_pages_follows_pagination(self):
        items = self.gh.pages("/repos/owner/repo/pulls/1/files")
        self.assertEqual(len(items), 101)
        pages = [p for m, p in Recorder.requests if "/files" in p]
        self.assertEqual(len(pages), 2, "should request a second page after a full one")

    def test_creates_comment_when_none_exists(self):
        action = self.gh.upsert_comment(1, "hello audit")
        self.assertEqual(action, "created")
        method, path, body = next(r for r in Recorder.requests if r[0] == "POST")
        self.assertTrue(path.endswith("/issues/1/comments"))
        self.assertEqual(json.loads(body)["body"], "hello audit")

    def test_updates_existing_marker_comment(self):
        Recorder.comments = [{"id": 42, "body": f"{main.COMMENT_MARKER}\nold report"}]
        action = self.gh.upsert_comment(1, "new report")
        self.assertEqual(action, "updated")
        method, path, body = next(r for r in Recorder.requests if r[0] == "PATCH")
        self.assertTrue(path.endswith("/issues/comments/42"))
        self.assertEqual(json.loads(body)["body"], "new report")
        self.assertFalse([r for r in Recorder.requests if r[0] == "POST"],
                         "must not create a second comment")

    def test_ignores_foreign_comments(self):
        Recorder.comments = [{"id": 41, "body": "a human review"}]
        self.assertEqual(self.gh.upsert_comment(1, "report"), "created")


class RenderTests(unittest.TestCase):
    def test_blocked_comment_names_the_findings(self):
        report = {
            "pr": 1, "title": "t", "verdict": "BLOCK",
            "findings": [
                {"id": "B5", "severity": "P1", "title": "No build output",
                 "status": "fail", "evidence": ["results/x/dist/a.js"]},
                {"id": "A2", "severity": "P2", "title": "README", "status": "pass",
                 "evidence": []},
            ],
        }
        body = main.render_comment(report)
        self.assertIn(main.COMMENT_MARKER, body)
        self.assertIn("BLOCK", body)
        self.assertIn("1 blocking finding", body)
        self.assertIn("results/x/dist/a.js", body)
        self.assertIn("AI agent (OpenHands)", body)


class SecretTests(unittest.TestCase):
    def test_env_var_wins_over_network(self):
        import os
        os.environ["MY_TEST_SECRET"] = "from-env"
        try:
            self.assertEqual(main.get_secret("MY_TEST_SECRET"), "from-env")
        finally:
            del os.environ["MY_TEST_SECRET"]


if __name__ == "__main__":
    unittest.main(verbosity=2)
