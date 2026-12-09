"""Tests for the view model: ranking, tiers, lost points, smoke and efficiency."""

import unittest

import model
from collect import Bundle, Report
from fixtures import fits_ask, ledger_entry, no_mistakes, report, smoke
from judge import Judge

JUDGES = {
    "simple": Judge({1: "S1 works", 2: "S2 no mistakes"}, 40.0),
    "complex": Judge({1: "C1 basics"}, 40.0),
}


def site(*reports, ledger=None):
    bundle = Bundle(tuple(reports), ledger or {})
    return model.build(bundle, JUDGES)


def scored(name, data, bench="simple"):
    return Report(name, bench, data)


def single(data, ledger=None):
    return site(scored("a", data), ledger=ledger).runs[0]


class RankingTests(unittest.TestCase):
    def test_higher_scores_rank_first_and_a_tie_shares_a_rank(self):
        built = site(
            scored("b", report([fits_ask(), no_mistakes(stop=False)])),
            scored("a", report([fits_ask(), no_mistakes(retry=False)])),
            scored("c", report([fits_ask(), no_mistakes(stop=False, retry=False)])),
            scored("d", report()),
        )
        ranks = [(run.name, run.rank) for run in built.benches[0].runs]
        self.assertEqual(ranks, [("d", 1), ("a", 2), ("b", 2), ("c", 4)])

    def test_benchmarks_are_ordered_by_name(self):
        built = site(scored("x", report(), "complex"), scored("y", report()))
        self.assertEqual([b.name for b in built.benches], ["complex", "simple"])

    def test_site_lists_every_run(self):
        built = site(scored("x", report(), "complex"), scored("y", report()))
        self.assertEqual(sorted(r.name for r in built.runs), ["x", "y"])

    def test_trail_is_the_gap_to_the_leader(self):
        built = site(
            scored("lead", report()),
            scored("next", report([fits_ask(), no_mistakes(stop=False)])),
        )
        leader, following = built.benches[0].runs
        self.assertEqual((leader.trail, following.trail), (0.0, 45.0))

    def test_bench_summary_names_the_leader_the_mean_and_the_cheapest(self):
        built = site(
            scored("a", report()),
            scored("b", report([fits_ask(), no_mistakes(stop=False)])),
            scored("c", report([fits_ask(), no_mistakes(stop=False, retry=False)])),
            ledger={
                "a": ledger_entry(total_tokens=2_000_000),
                "b": ledger_entry(total_tokens=500_000),
            },
        )
        bench = built.benches[0]
        self.assertEqual(bench.leader.name, "a")
        self.assertEqual(bench.mean, 55.0)
        self.assertEqual(bench.most_efficient.name, "b")

    def test_a_benchmark_without_token_counts_has_no_cheapest_run(self):
        built = site(scored("a", report()))
        self.assertIsNone(built.benches[0].most_efficient)


class TierTests(unittest.TestCase):
    def test_tier_points_and_weights_sum_its_categories(self):
        run = single(report([fits_ask(), no_mistakes(stop=False)]))
        tiers = [(t.number, t.label, t.points, t.weight) for t in run.tiers]
        self.assertEqual(
            tiers, [(1, "S1 works", 10.0, 10), (2, "S2 no mistakes", 45.0, 90)]
        )

    def test_an_unknown_tier_gets_a_plain_label(self):
        bundle = Bundle((scored("a", report()),), {})
        built = model.build(bundle, {"simple": Judge({}, 40.0)})
        self.assertEqual(built.runs[0].tiers[0].label, "Tier 1")

    def test_bench_keeps_the_rubric_of_its_first_run(self):
        built = site(scored("a", report()))
        self.assertEqual(built.benches[0].tiers, built.runs[0].tiers)


class LostPointsTests(unittest.TestCase):
    def test_a_missed_item_costs_its_share_of_the_category_weight(self):
        run = single(report([fits_ask(), no_mistakes(stop=False)]))
        ((category, missed),) = run.lost
        self.assertEqual(
            (category.id, missed.label, missed.cost),
            ("no_mistakes", "stop a reply", 45.0),
        )

    def test_missed_items_are_listed_most_expensive_first(self):
        run = single(report([fits_ask(ok=False), no_mistakes(stop=False, retry=False)]))
        lost = [(c.id, i.label, i.cost) for c, i in run.lost]
        self.assertEqual(
            lost,
            [
                ("no_mistakes", "stop a reply", 45.0),
                ("no_mistakes", "retry", 45.0),
                ("fits_ask", "talks to ollama", 6.0),
                ("fits_ask", "web app", 4.0),
            ],
        )

    def test_a_full_score_loses_nothing(self):
        self.assertEqual(single(report()).lost, ())


class SmokeStatusTests(unittest.TestCase):
    def status(self, smoke_data="keep", **fields):
        if smoke_data != "keep":
            fields["smoke"] = smoke_data
        return single(report(**fields)).status

    def test_no_smoke_block_means_not_run(self):
        self.assertEqual(self.status(None), "none")

    def test_clean_gates_pass(self):
        self.assertEqual(self.status(), "pass")

    def test_a_failed_offline_check_warns(self):
        self.assertEqual(self.status(smoke(offline_ok=False)), "warn")

    def test_a_failed_reload_check_warns(self):
        self.assertEqual(self.status(smoke(reload_ok=False)), "warn")

    def test_a_missing_model_list_warns(self):
        self.assertEqual(self.status(smoke(models_ok=False)), "warn")

    def test_failed_shipped_tests_warn(self):
        self.assertEqual(self.status(smoke(tests_ran=True, tests_passed=False)), "warn")

    def test_passing_shipped_tests_still_pass(self):
        self.assertEqual(self.status(smoke(tests_ran=True, tests_passed=True)), "pass")

    def test_console_errors_warn(self):
        self.assertEqual(self.status(smoke(console_errors=["TypeError"])), "warn")

    def test_page_errors_warn(self):
        self.assertEqual(self.status(smoke(page_errors=["TypeError"])), "warn")

    def test_a_failed_boot_gate_fails(self):
        self.assertEqual(self.status(smoke(boot_ok=False)), "fail")

    def test_a_failed_chat_gate_fails(self):
        self.assertEqual(self.status(smoke(chat_ok=False)), "fail")

    def test_a_capped_score_fails(self):
        self.assertEqual(self.status(gate_failed="app failed to boot"), "fail")

    def test_unrun_checks_do_not_change_a_pass(self):
        self.assertEqual(self.status(smoke(reload_ok=None, models_ok=None)), "pass")


class EfficiencyTests(unittest.TestCase):
    def test_without_a_ledger_entry_nothing_is_recorded(self):
        self.assertFalse(single(report()).efficiency.recorded)

    def test_ledger_values_are_kept_as_recorded(self):
        entry = ledger_entry(wall_time="12m30s", human_nudges=2, steps=9)
        efficiency = single(report(), ledger={"a": entry}).efficiency
        self.assertTrue(efficiency.recorded)
        self.assertEqual(
            (
                efficiency.entrant,
                efficiency.wall_time,
                efficiency.nudges,
                efficiency.steps,
            ),
            ("model-a (harness)", "12m30s", 2, 9),
        )

    def test_points_per_million_tokens(self):
        efficiency = single(report(), ledger={"a": ledger_entry()}).efficiency
        self.assertEqual(efficiency.points_per_million(100.0), 100.0)

    def test_points_per_million_needs_a_token_count(self):
        entry = ledger_entry(total_tokens=None)
        efficiency = single(report(), ledger={"a": entry}).efficiency
        self.assertIsNone(efficiency.points_per_million(100.0))

    def test_token_composition_shares(self):
        entry = ledger_entry()
        efficiency = single(report(), ledger={"a": entry}).efficiency
        self.assertEqual(efficiency.composition, (0.2, 0.7, 0.1))

    def test_composition_needs_all_three_parts(self):
        entry = ledger_entry(output_tokens=None)
        efficiency = single(report(), ledger={"a": entry}).efficiency
        self.assertIsNone(efficiency.composition)

    def test_unknown_ledger_fields_are_ignored(self):
        entry = ledger_entry(surprise="value")
        self.assertTrue(single(report(), ledger={"a": entry}).efficiency.recorded)
