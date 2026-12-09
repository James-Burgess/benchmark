"""Tests for the invariants a deploy must satisfy."""

import unittest

import validate
from collect import Report
from errors import DashboardError
from fixtures import fresh, fits_ask, no_mistakes, report, smoke
from judge import Judge

GATE_CAP = 40.0


def named(data, name="example", bench="simple") -> Report:
    return Report(name, bench, data)


class ReportRuleTests(unittest.TestCase):
    def setUp(self):
        self.data = fresh(report())

    def problems(self, data=None, name="example"):
        data = self.data if data is None else data
        return validate.report_problems(named(data, name), GATE_CAP)

    def test_a_well_formed_report_has_no_problems(self):
        self.assertEqual(self.problems(), [])

    def test_score_must_follow_from_the_categories(self):
        self.data["score"] = 99.0
        self.assertEqual(
            self.problems(), ["score 99.0 does not match its categories (100.0)"]
        )

    def test_weights_must_sum_to_100(self):
        self.data["categories"][1]["weight"] = 80
        self.assertTrue(any("weights" in p for p in self.problems()))

    def test_category_points_must_follow_from_its_items(self):
        self.data["categories"][0]["points"] = 5.0
        self.assertTrue(any("points" in p for p in self.problems()))

    def test_category_max_is_the_sum_of_its_item_points(self):
        self.data["categories"][0]["max"] = 99
        self.assertTrue(any("max" in p for p in self.problems()))

    def test_category_earned_is_the_sum_of_its_item_earnings(self):
        self.data["categories"][0]["earned"] = 3
        self.assertTrue(any("earned" in p for p in self.problems()))

    def test_an_item_earns_all_or_nothing(self):
        self.data["categories"][0]["items"][0]["earned"] = 2
        self.assertTrue(any("earns 2 of 4" in p for p in self.problems()))

    def test_bench_must_match_the_directory(self):
        self.data["bench"] = "complex"
        self.assertEqual(
            self.problems(),
            ["filed under chat-simple but scored with the complex judge"],
        )

    def test_run_name_must_be_safe_as_a_file_name(self):
        self.assertEqual(
            self.problems(name="../etc"),
            ["run name '../etc' is not a safe file name"],
        )

    def test_missing_fields_are_named(self):
        del self.data["score"]
        del self.data["categories"]
        self.assertEqual(self.problems(), ["missing 'score'", "missing 'categories'"])

    def test_a_report_that_is_not_an_object_is_rejected(self):
        self.assertEqual(self.problems([]), ["report is not an object"])

    def test_an_uncapped_report_carries_no_raw_score(self):
        self.data["raw_score"] = 100.0
        self.assertEqual(self.problems(), ["an uncapped report carries a raw score"])


class CappedReportTests(unittest.TestCase):
    """A report the judge capped, built here from a raw score of 10."""

    def problems(self, **fields):
        data = report([fits_ask(), no_mistakes(stop=False, retry=False)])
        data.update(score=10.0, raw_score=10.0, gate_failed="app failed to boot")
        data.update(fields)
        return validate.report_problems(named(data), GATE_CAP)

    def test_a_capped_report_keeps_its_raw_score(self):
        self.assertEqual(self.problems(), [])

    def test_raw_score_must_follow_from_the_categories(self):
        self.assertEqual(
            self.problems(raw_score=60.0)[:1],
            ["raw score 60.0 does not match its categories (10.0)"],
        )

    def test_a_capped_score_may_not_exceed_the_cap(self):
        self.assertEqual(
            self.problems(score=50.0),
            ["capped score 50.0 is not the lower of raw score 10.0 and the cap 40"],
        )

    def test_a_capped_score_may_not_exceed_its_raw_score(self):
        self.assertEqual(
            self.problems(score=40.0),
            ["capped score 40.0 is not the lower of raw score 10.0 and the cap 40"],
        )

    def test_the_cap_can_lower_the_score(self):
        high = report([fits_ask(), no_mistakes(retry=False)])
        high.update(score=40.0, raw_score=55.0, gate_failed="app failed to boot")
        self.assertEqual(validate.report_problems(named(high), GATE_CAP), [])

    def test_a_gate_failure_needs_a_raw_score(self):
        data = report([fits_ask(), no_mistakes(stop=False)])
        data.update(score=40.0, gate_failed="app failed to boot")
        self.assertEqual(
            validate.report_problems(named(data), GATE_CAP),
            ["a capped report carries no raw score"],
        )


class RubricTests(unittest.TestCase):
    def setUp(self):
        self.judges = {"simple": Judge({1: "one", 2: "two"}, GATE_CAP)}

    def problems(self, *reports):
        return validate.rubric_problems(reports)

    def test_runs_of_one_benchmark_may_share_a_rubric(self):
        reports = (named(report(), "a"), named(fresh(report()), "b"))
        self.assertEqual(self.problems(*reports), [])

    def test_runs_of_different_benchmarks_may_differ(self):
        reports = (
            named(report(), "a", "simple"),
            named(report([fits_ask()]), "b", "complex"),
        )
        self.assertEqual(self.problems(*reports), [])

    def test_a_changed_weight_is_reported(self):
        other = fresh(report())
        other["categories"][0]["weight"] = 12
        problems = self.problems(named(report(), "a"), named(other, "b"))
        self.assertEqual(len(problems), 1)
        self.assertIn("'a' and 'b'", problems[0])
        self.assertIn("fits_ask", problems[0])
        self.assertIn("weight", problems[0])

    def test_a_changed_item_is_reported(self):
        other = fresh(report())
        other["categories"][1]["items"][0]["label"] = "stop a stream"
        problems = self.problems(named(report(), "a"), named(other, "b"))
        self.assertIn("items", problems[0])

    def test_a_changed_category_list_is_reported(self):
        other = report([fits_ask()])
        other["score"] = 10.0
        problems = self.problems(named(report(), "a"), named(other, "b"))
        self.assertIn("categories", problems[0])

    def test_validate_names_the_run_and_every_problem(self):
        broken = fresh(report())
        broken["score"] = 1.0
        reports = (named(broken, "a"), named(report(), "b"))
        with self.assertRaises(DashboardError) as caught:
            validate.validate(reports, self.judges)
        self.assertIn("a:", str(caught.exception))
        self.assertIn("score 1.0", str(caught.exception))

    def test_validate_passes_reports_that_break_no_rule(self):
        reports = (named(report(), "a"),)
        validate.validate(reports, self.judges)
