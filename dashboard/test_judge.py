"""Tests for loading the judge of each benchmark."""

import tempfile
import unittest
from pathlib import Path

import judge
from errors import DashboardError

REPO_ROOT = Path(__file__).resolve().parent.parent


def repo_with_judge(source: str) -> Path:
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    audit = root / "chat-demo" / "audit"
    audit.mkdir(parents=True)
    (audit / "scorecard.py").write_text(source, "utf-8")
    tmp.cleanup = lambda: (tmp.cleanup(), None)[1]  # noqa: kept simple
    return root


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.audit = self.root / "chat-demo" / "audit"
        self.audit.mkdir(parents=True)

    def judge_source(self, text: str) -> None:
        (self.audit / "scorecard.py").write_text(text, "utf-8")

    def test_loads_tier_labels_and_gate_cap_from_the_benchmark_judge(self):
        loaded = judge.load("simple", REPO_ROOT)
        self.assertEqual(loaded.gate_cap, 40.0)
        self.assertEqual(loaded.tier_labels[1], "S1 does it work")

    def test_fails_when_the_benchmark_has_no_judge(self):
        with self.assertRaisesRegex(DashboardError, "no judge"):
            judge.load("complex", REPO_ROOT)

    def test_fails_when_the_judge_has_no_tier_labels_for_the_benchmark(self):
        self.judge_source("RUNTIME_GATE_CAP = 40.0\nTIER_LABELS = {}\n")
        with self.assertRaisesRegex(DashboardError, "tier labels"):
            judge.load("demo", self.root)

    def test_fails_when_the_judge_has_no_gate_cap(self):
        self.judge_source("TIER_LABELS = {'demo': {1: 'one'}}\n")
        with self.assertRaisesRegex(DashboardError, "RUNTIME_GATE_CAP"):
            judge.load("demo", self.root)

    def test_reads_the_tier_labels_of_the_named_benchmark(self):
        self.judge_source(
            "RUNTIME_GATE_CAP = 25.0\n"
            "TIER_LABELS = {'demo': {1: 'D1 basics'}, 'other': {1: 'O1'}}\n"
        )
        self.assertEqual(judge.load("demo", self.root).tier_labels, {1: "D1 basics"})
