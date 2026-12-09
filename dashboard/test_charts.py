"""Tests for the inline SVG charts."""

import unittest

import charts
import model
from collect import Bundle, Report
from fixtures import fits_ask, ledger_entry, no_mistakes, report
from htmlcheck import elements, texts as svg_texts, unclosed
from judge import Judge

JUDGES = {"simple": Judge({1: "S1 works", 2: "S2 no mistakes"}, 40.0)}
PART = report([fits_ask(), no_mistakes(stop=False)])


def run_of(data, entry=None):
    ledger = {"a": entry} if entry else {}
    built = model.build(Bundle((Report("a", "simple", data),), ledger), JUDGES)
    return built.runs[0]


def runs_of(*specs):
    reports = tuple(
        Report(name, "simple", report(score=points)) for name, points, _ in specs
    )
    ledger = {
        name: ledger_entry(total_tokens=tokens) for name, _, tokens in specs if tokens
    }
    return model.build(Bundle(reports, ledger), JUDGES).runs


def widths(found):
    return [float(element["width"]) for element in found]


class ScoreBarTests(unittest.TestCase):
    def bar(self, data=PART):
        return str(charts.score_bar(run_of(data)))

    def earned(self, bar):
        return [s for s in elements(bar, "rect") if "data-tier" in s]

    def test_each_tier_with_points_is_one_segment(self):
        earned = self.earned(self.bar())
        self.assertEqual(
            [(s["data-tier"], float(s["width"])) for s in earned],
            [("1", 10.0), ("2", 45.0)],
        )

    def test_earned_segments_start_where_the_last_one_ended(self):
        self.assertEqual([float(s["x"]) for s in self.earned(self.bar())], [0.0, 10.0])

    def test_a_tier_without_points_has_no_segment(self):
        data = report([fits_ask(ok=False), no_mistakes()])
        self.assertEqual([s["data-tier"] for s in self.earned(self.bar(data))], ["2"])

    def test_the_bar_is_an_image_naming_the_score_and_its_tiers(self):
        bar = self.bar()
        self.assertIn('role="img"', bar)
        self.assertIn("<title>55 of 100: S1 works 10, S2 no mistakes 45</title>", bar)

    def test_the_bar_is_well_formed(self):
        self.assertEqual(unclosed(self.bar()), [])


class TokenBarTests(unittest.TestCase):
    def bar(self, entry=ledger_entry(), scale=1_000_000):
        efficiency = run_of(report(), entry).efficiency
        return str(charts.token_bar(efficiency, scale))

    def parts(self, bar):
        return [s for s in elements(bar, "rect") if "data-part" in s]

    def test_segments_follow_the_composition_on_a_shared_scale(self):
        parts = self.parts(self.bar(scale=2_000_000))
        self.assertEqual(
            [(s["data-part"], float(s["width"])) for s in parts],
            [("uncached", 100.0), ("cached", 350.0), ("output", 50.0)],
        )

    def test_the_largest_run_fills_the_bar(self):
        self.assertEqual(
            widths(elements(self.bar(), "rect")), [1000.0, 200.0, 700.0, 100.0]
        )

    def test_title_lists_the_total_and_the_shares(self):
        self.assertIn(
            "<title>1,000,000 tokens: 20.0% uncached input, "
            "70.0% cached input, 10.0% output</title>",
            self.bar(),
        )

    def test_without_a_composition_the_bar_stays_empty(self):
        bar = self.bar(entry=None)
        self.assertEqual(self.parts(bar), [])
        self.assertIn("<title>token composition not recorded</title>", bar)

    def test_the_bar_is_well_formed(self):
        self.assertEqual(unclosed(self.bar()), [])


class ScatterTests(unittest.TestCase):
    def chart(self, *specs):
        return str(charts.scatter(runs_of(*specs)))

    def points(self, *specs):
        return elements(self.chart(*specs), "circle")

    def test_one_point_per_run_with_a_token_count(self):
        points = self.points(
            ("a", 90.0, 2_000_000), ("b", 50.0, None), ("c", 70.0, 1_000_000)
        )
        self.assertEqual([p["data-run"] for p in points], ["c", "a"])

    def test_points_rise_with_the_score(self):
        low, high = self.points(("low", 40.0, 1_000_000), ("high", 90.0, 2_000_000))
        self.assertLess(float(high["cy"]), float(low["cy"]))

    def test_points_move_right_with_more_tokens(self):
        small, large = self.points(
            ("small", 40.0, 1_000_000), ("large", 90.0, 5_000_000)
        )
        self.assertLess(float(small["cx"]), float(large["cx"]))

    def test_each_point_names_its_run_in_a_title(self):
        chart = self.chart(("a", 90.0, 2_315_703))
        self.assertIn("<title>a: 90.0 at 2,315,703 tokens</title>", chart)

    def test_the_token_axis_reads_in_millions(self):
        labels = svg_texts(self.chart(("a", 90.0, 5_240_950)))
        self.assertEqual([t for t in labels if t.endswith("M")], ["2M", "4M", "6M"])

    def test_the_score_axis_runs_from_0_to_100(self):
        labels = svg_texts(self.chart(("a", 90.0, 1_000_000)))
        for tick in ("0", "25", "50", "75", "100"):
            self.assertIn(tick, labels)

    def test_without_token_counts_the_chart_says_so(self):
        chart = self.chart(("a", 90.0, None))
        self.assertIn("<title>No run recorded a token count</title>", chart)
        self.assertEqual(self.points(("a", 90.0, None)), [])

    def test_the_chart_is_well_formed(self):
        self.assertEqual(unclosed(self.chart(("a", 90.0, 1_000_000))), [])
