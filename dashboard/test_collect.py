"""Tests for reading score files and efficiency ledgers."""

import json
import tempfile
import unittest
from pathlib import Path

import collect
from errors import DashboardError
from fixtures import fresh, ledger_entry, report


class CollectTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        text = data if isinstance(data, str) else json.dumps(data)
        path.write_text(text, "utf-8")

    def collect(self):
        return collect.collect(self.root)

    def test_reads_every_score_file_in_name_order(self):
        self.write("chat-simple/audit/results/b.json", report())
        self.write("chat-simple/audit/results/a.json", report())
        bundle = self.collect()
        self.assertEqual([r.name for r in bundle.reports], ["a", "b"])
        self.assertEqual(bundle.reports[0].bench, "simple")
        self.assertEqual(bundle.reports[0].data["score"], 100)

    def test_benchmark_comes_from_the_audit_directory(self):
        self.write("chat-complex/audit/results/a.json", report(bench="complex"))
        self.assertEqual(self.collect().reports[0].bench, "complex")

    def test_merges_the_ledger_of_every_benchmark(self):
        self.write("chat-simple/audit/efficiency.json", {"a": ledger_entry()})
        self.write("chat-complex/audit/efficiency.json", {"b": ledger_entry()})
        self.assertEqual(sorted(self.collect().ledger), ["a", "b"])

    def test_ledger_is_empty_without_ledger_files(self):
        self.assertEqual(self.collect().ledger, {})

    def test_ignores_files_that_are_not_json(self):
        self.write("chat-simple/audit/results/NOTES.md", "hello")
        self.assertEqual(self.collect().reports, ())

    def test_fails_when_two_score_files_share_a_run_name(self):
        self.write("chat-simple/audit/results/a.json", report())
        self.write("chat-complex/audit/results/a.json", report(bench="complex"))
        with self.assertRaisesRegex(DashboardError, "scored twice"):
            self.collect()

    def test_fails_when_a_run_name_is_in_two_ledgers(self):
        self.write("chat-simple/audit/efficiency.json", {"a": ledger_entry()})
        self.write("chat-complex/audit/efficiency.json", {"a": ledger_entry()})
        with self.assertRaisesRegex(DashboardError, "two ledgers"):
            self.collect()

    def test_fails_on_a_score_file_that_is_not_json(self):
        self.write("chat-simple/audit/results/a.json", "{not json")
        with self.assertRaisesRegex(DashboardError, "cannot read"):
            self.collect()

    def test_fails_when_a_ledger_entry_is_not_an_object(self):
        self.write("chat-simple/audit/efficiency.json", {"a": 3})
        with self.assertRaisesRegex(DashboardError, "not an object"):
            self.collect()

    def test_reports_carry_the_file_stem_as_name(self):
        self.write("chat-simple/audit/results/run-9.json", fresh(report()))
        self.assertEqual(self.collect().reports[0].name, "run-9")
