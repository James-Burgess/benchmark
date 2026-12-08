"""Tests for the deterministic mock Ollama server and live smoke helpers."""

import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import smoke


class MockOllamaTests(unittest.TestCase):
    def setUp(self):
        self.mock = smoke.MockOllamaServer()
        self.mock.start()

    def tearDown(self):
        self.mock.stop()

    def test_tags_returns_mock_model(self):
        with urllib.request.urlopen(f"{self.mock.base_url}/api/tags") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["models"][0]["name"], smoke.MOCK_MODEL)

    def test_chat_streams_ndjson_chunks(self):
        req = urllib.request.Request(
            f"{self.mock.base_url}/api/chat",
            data=json.dumps({"model": smoke.MOCK_MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            lines = [json.loads(line) for line in resp.read().decode("utf-8").splitlines() if line.strip()]
        assembled = "".join(c["message"]["content"] for c in lines)
        self.assertEqual(assembled, smoke.MOCK_REPLY_FULL)
        self.assertTrue(lines[-1]["done"])

    def test_fail_mode_returns_500(self):
        self.mock.fail_mode = True
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{self.mock.base_url}/api/tags")
        self.assertEqual(ctx.exception.code, 500)


class SmokeHelperTests(unittest.TestCase):
    def test_detect_start_command_prefers_direct_node(self):
        root = Path(tempfile.mkdtemp())
        (root / "package.json").write_text(json.dumps({"scripts": {"start": "node server.js"}}))
        self.assertEqual(smoke.detect_start_command(root), ["node", "server.js"])

    def test_detect_start_command_falls_back_to_server_file(self):
        root = Path(tempfile.mkdtemp())
        (root / "server.mjs").write_text("console.log('hi')")
        self.assertEqual(smoke.detect_start_command(root), ["node", "server.mjs"])

    def test_run_shipped_tests_executes_node_script(self):
        root = Path(tempfile.mkdtemp())
        (root / "ok.mjs").write_text("console.log('ok');\n")
        (root / "package.json").write_text(json.dumps({"scripts": {"test": "node ok.mjs"}}))
        res = smoke.run_shipped_tests(root)
        self.assertTrue(res["tests_ran"])
        self.assertTrue(res["tests_passed"])

    def test_run_shipped_tests_reports_failure(self):
        root = Path(tempfile.mkdtemp())
        (root / "bad.mjs").write_text("process.exit(1);\n")
        (root / "package.json").write_text(json.dumps({"scripts": {"test": "node bad.mjs"}}))
        res = smoke.run_shipped_tests(root)
        self.assertTrue(res["tests_ran"])
        self.assertFalse(res["tests_passed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
