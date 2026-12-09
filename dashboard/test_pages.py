"""Tests for the index page and the run page."""

import unittest

import index_page
import model
import run_page
from collect import Bundle, Report
from fixtures import fits_ask, ledger_entry, no_mistakes, report, smoke
from htmlcheck import elements, outer, text_of, unclosed
from judge import Judge

JUDGES = {"simple": Judge({1: "S1 works", 2: "S2 no mistakes"}, 40.0)}
SCRIPT = "<script>alert(1)</script>"
ESCAPED = "&lt;script&gt;alert(1)&lt;/script&gt;"


def build() -> model.Site:
    """Three runs: a full-score leader with tokens, a runner-up and a capped run."""
    following = report(
        [fits_ask(), no_mistakes(stop=False)],
        smoke=smoke(reload_ok=False, console_errors=["Uncaught TypeError: boom"]),
        note=f"Verification happened but was not delivered. {SCRIPT}",
    )
    following["categories"][0]["items"][0]["evidence"] = f"index.html:1 `{SCRIPT}`"
    capped = report(
        [fits_ask(), no_mistakes(stop=False)],
        score=40.0,
        raw_score=55.0,
        gate_failed="app failed to boot / serve HTTP 200",
        warning="Filed under chat-simple, scored with the simple judge.",
        smoke=smoke(boot_ok=False, chat_ok=False),
    )
    leader = report(
        smoke=smoke(tests_ran=True, tests_passed=True, tests_detail="exit 0: 3 passed")
    )
    reports = (
        Report("next", "simple", following),
        Report("capped", "simple", capped),
        Report("lead", "simple", leader),
    )
    ledger = {
        "next": ledger_entry(entrant=f"model-b {SCRIPT}", total_tokens=None),
        "lead": ledger_entry(
            total_tokens=2_000_000,
            uncached_input_tokens=500_000,
            cached_input_tokens=1_400_000,
            output_tokens=100_000,
        )
    }
    return model.build(Bundle(reports, ledger), JUDGES)


def index() -> str:
    return index_page.render(build(), footer="master@a1b2c3d")


def page_of(name: str) -> str:
    site = build()
    run = next(run for run in site.runs if run.name == name)
    return run_page.render(run, site, footer="master@a1b2c3d")


class IndexPageTests(unittest.TestCase):
    def test_names_the_site_and_links_the_stylesheet(self):
        html_text = index()
        self.assertIn("<title>Benchmark scores</title>", html_text)
        self.assertIn('<link rel="stylesheet" href="style.css">', html_text)

    def test_summarises_the_field_in_one_sentence(self):
        summary = text_of(outer(index(), "p", "summary"))
        self.assertEqual(
            summary,
            "3 runs scored. lead leads at 100.0. The field averages 65.0. "
            "lead earns most per million tokens, 50.",
        )

    def test_a_shared_lead_is_stated_as_shared(self):
        html_text = index_page.render(
            model.build(
                Bundle(
                    (Report("a", "simple", report()), Report("b", "simple", report())),
                    {},
                ),
                JUDGES,
            )
        )
        self.assertIn(
            "a and b share the lead at 100.0",
            text_of(outer(html_text, "p", "summary")),
        )

    def test_leaderboard_ranks_runs_and_links_each_run_page(self):
        board = outer(index(), "table", "leaderboard")
        self.assertEqual(
            [a["href"] for a in elements(board, "a")],
            ["runs/lead.html", "runs/next.html", "runs/capped.html"],
        )
        self.assertLess(board.index("100.0"), board.index("55.0"))
        self.assertLess(board.index("55.0"), board.index("40.0"))
        self.assertIn("45 behind the leader", board)

    def test_leaderboard_shows_entrant_and_smoke_status(self):
        board = outer(index(), "table", "leaderboard")
        self.assertIn("model-a (harness)", board)
        self.assertIn("not recorded", board)
        self.assertIn('status-pass">pass', board)
        self.assertIn('status-warn">warn', board)
        self.assertIn('status-fail">fail', board)

    def test_heatmap_has_one_cell_per_run_and_category(self):
        chart = outer(index(), "table", "heatmap")
        cells = [td for td in elements(chart, "td") if "cell" in td.get("class", "")]
        self.assertEqual(len(cells), 6)
        self.assertEqual(cells[2]["style"], "--fill: 1.000")
        self.assertEqual(cells[3]["style"], "--fill: 0.500")
        self.assertIn("45/90", chart)

    def test_heatmap_groups_categories_under_tier_headings(self):
        chart = outer(index(), "table", "heatmap")
        groups = [th for th in elements(chart, "th") if th.get("scope") == "colgroup"]
        self.assertEqual(len(groups), 2)
        self.assertIn("S2 no mistakes", chart)

    def test_smoke_table_states_each_check_in_words(self):
        table = outer(index(), "table", "smoke")
        for word in ("pass", "fail", "not declared", "passed"):
            self.assertIn(word, table)
        self.assertEqual(len(elements(table, "tbody")), 1)
        self.assertEqual(len(elements(table, "tr")) - 1, 3)

    def test_efficiency_table_keeps_cost_apart_from_quality(self):
        table = outer(index(), "table", "efficiency")
        for text in ("2,000,000", "77.8%", "not recorded", "50"):
            self.assertIn(text, table)

    def test_efficiency_section_plots_score_against_tokens(self):
        section = outer(index(), "section", "efficiency")
        self.assertIn('class="chart chart-scatter"', section)

    def test_rubric_lists_tiers_categories_and_items(self):
        section = outer(index(), "section", "rubric-simple")
        for text in ("S1 works", "fits ask", "no mistakes", "web app", "stop a reply"):
            self.assertIn(text, section)

    def test_escapes_the_ledger_text_it_shows(self):
        html_text = index()
        self.assertNotIn("<script", html_text)
        self.assertIn(f"model-b {ESCAPED}", html_text)

    def test_every_link_is_relative(self):
        for anchor in elements(index(), "a"):
            self.assertFalse(anchor["href"].startswith("/"), anchor["href"])
            self.assertNotIn("://", anchor["href"])

    def test_the_page_is_well_formed(self):
        self.assertEqual(unclosed(index()), [])

    def test_footer_names_the_commit(self):
        self.assertIn("<footer>Built from master@a1b2c3d</footer>", index())


class RunPageTests(unittest.TestCase):
    def test_header_states_the_score_and_the_rank(self):
        html_text = page_of("next")
        self.assertIn("<title>next · 55.0</title>", html_text)
        self.assertIn("<h1>next</h1>", html_text)
        self.assertIn("out of 100", html_text)
        self.assertIn("rank 2 of 3 in chat-simple", html_text)
        self.assertIn('status-warn">warn', html_text)

    def test_links_are_relative_to_the_runs_directory(self):
        html_text = page_of("next")
        self.assertIn('<link rel="stylesheet" href="../style.css">', html_text)
        self.assertIn('href="../index.html"', html_text)
        for anchor in elements(html_text, "a"):
            self.assertTrue(anchor["href"].startswith(("../", "#")), anchor["href"])

    def test_lists_missed_items_most_expensive_first(self):
        section = outer(page_of("next"), "section", "lost")
        self.assertIn("45 of 100 points lost", section)
        self.assertIn("stop a reply", section)
        self.assertIn("no mistakes", section)

    def test_a_full_score_lost_nothing(self):
        self.assertIn("This run lost no points.", page_of("lead"))

    def test_every_rubric_item_is_marked_earned_or_missed_with_evidence(self):
        html_text = page_of("next")
        self.assertIn('status-pass">earned', html_text)
        self.assertIn('status-missed">missed', html_text)
        self.assertIn('<code class="evidence">index.html:1', html_text)
        self.assertIn(ESCAPED, html_text)

    def test_notices_report_the_cap_the_warning_and_the_note(self):
        capped = page_of("capped")
        for text in (
            "Capped at 40",
            "raw score of 55.0",
            "app failed to boot / serve HTTP 200",
            "Filed under chat-simple",
        ):
            self.assertIn(text, capped)
        noted = page_of("next")
        self.assertIn(ESCAPED, noted)
        self.assertNotIn("<script", noted)

    def test_smoke_table_lists_console_and_page_errors(self):
        section = outer(page_of("next"), "section", "smoke")
        self.assertIn("Uncaught TypeError: boom", section)
        self.assertIn("fail", section)

    def test_metrics_are_labelled(self):
        section = outer(page_of("lead"), "section", "metrics")
        self.assertIn("Code files", section)
        self.assertIn("Lines of code", section)

    def test_efficiency_comes_from_the_ledger_or_says_so(self):
        recorded = outer(page_of("lead"), "section", "efficiency")
        self.assertIn("2,000,000", recorded)
        self.assertIn("50 points per million tokens", recorded)
        self.assertIn(
            "The efficiency ledger has no entry for this run.", page_of("capped")
        )

    def test_the_page_is_well_formed(self):
        for name in ("lead", "next", "capped"):
            self.assertEqual(unclosed(page_of(name)), [])
