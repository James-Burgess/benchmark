"""Tests for dashboard.build."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

DASHBOARD_DIR = Path(__file__).resolve().parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

import build  # noqa: E402
import fixtures  # noqa: E402
import htmlcheck  # noqa: E402


class BuildTests(unittest.TestCase):
    def test_build_site_emits_index_runs_style_and_nojekyll(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audit = root / "chat-demo" / "audit"
            (audit / "results").mkdir(parents=True)
            (audit / "scorecard.py").write_text(
                'RUNTIME_GATE_CAP = 40.0\nTIER_LABELS = {"demo": {1: "Core", 2: "Features", 3: "Quality"}}\n',
                encoding="utf-8",
            )
            (audit / "results" / "run-a.json").write_text(
                json.dumps(fixtures.report(bench="demo")),
                encoding="utf-8",
            )
            out = root / "out"
            build.build_site(root=root, out=out, footer="test footer")

            self.assertTrue((out / ".nojekyll").is_file())
            self.assertTrue((out / "style.css").is_file())
            self.assertTrue((out / "index.html").is_file())
            self.assertTrue((out / "runs" / "run-a.html").is_file())

            index_html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("run-a", index_html)
            self.assertIn("test footer", index_html)


if __name__ == "__main__":
    unittest.main()
