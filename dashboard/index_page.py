"""The index page: every benchmark ranked, compared, smoke tested and costed."""

from __future__ import annotations

from collections.abc import Sequence

import charts
from layout import badge, check, section, shell, smoke_badge, table
from markup import MISSING, Safe, join, num, percent, score, tag, thousands
from model import Bench, Run, Site

SMOKE_CHECKS = (
    ("boot", "Boot"),
    ("models", "Models"),
    ("chat", "Chat"),
    ("reload", "Reload"),
    ("offline", "Offline"),
)


def render(site: Site, footer: str = "", app_runs: set[str] | frozenset[str] = frozenset()) -> str:
    """Write the index page for every benchmark in ``site``."""
    runs = sorted(site.runs, key=lambda run: (run.bench, run.rank))
    one_bench = len(site.benches) == 1
    nav = [(f"chat-{bench.name}", f"#chat-{bench.name}") for bench in site.benches]
    nav += [("Smoke gate", "#smoke"), ("Efficiency", "#efficiency")]
    nav += [
        (
            "Rubric" if one_bench else f"Rubric: chat-{bench.name}",
            f"#rubric-{bench.name}",
        )
        for bench in site.benches
    ]
    main = join(
        [
            tag("h1", "Benchmark scores"),
            *[bench_section(bench, app_runs=app_runs) for bench in site.benches],
            smoke_section(runs),
            efficiency_section(runs),
            *[rubric_section(bench) for bench in site.benches],
        ],
        sep="\n",
    )
    return shell("Benchmark scores", main, nav, footer=footer)


def bench_section(bench: Bench, app_runs: set[str] | frozenset[str] = frozenset()) -> Safe:
    return section(
        f"chat-{bench.name}",
        tag("code", f"chat-{bench.name}"),
        summary(bench),
        leaderboard(bench, app_runs=app_runs),
        heatmap(bench),
    )


def summary(bench: Bench) -> Safe:
    """One sentence on the field, and one on the cheapest run."""
    count = len(bench.runs)
    leaders = [run for run in bench.runs if run.rank == 1]
    text = [f"{count} {'run' if count == 1 else 'runs'} scored. ", _listing(leaders)]
    lead = "leads at" if len(leaders) == 1 else "share the lead at"
    text += [
        f" {lead} {score(bench.leader.score)}. The field averages {score(bench.mean)}."
    ]
    best = bench.most_efficient
    if best:
        rate = best.efficiency.points_per_million(best.score)
        text += [" ", run_link(best), f" earns most per million tokens, {num(rate)}."]
    return tag("p", *text, class_="summary")


def leaderboard(bench: Bench, app_runs: set[str] | frozenset[str] = frozenset()) -> Safe:
    """Every run of one benchmark, best first."""
    rows = [_leaderboard_row(run, app_runs=app_runs) for run in bench.runs]
    return table(
        "Leaderboard",
        ["Rank", "Run", "Entrant", "Score", "Earned by tier", "Smoke"],
        rows,
        kind="leaderboard",
    )


def heatmap(bench: Bench) -> Safe:
    """Points per category for every run, shaded by the fraction earned."""
    tiers, categories = bench.tiers, [c for t in bench.tiers for c in t.categories]
    groups = [tag("th", "Run", scope="col", rowspan="2")]
    groups += [
        tag("th", tier.label, scope="colgroup", colspan=str(len(tier.categories)))
        for tier in tiers
    ]
    groups.append(tag("th", "Score", scope="col", rowspan="2"))
    names = [
        tag("th", c.name, tag("small", num(c.weight)), scope="col") for c in categories
    ]
    rows = [
        tag(
            "tr",
            tag("th", run_link(run), scope="row"),
            *[_cell(run, c) for c in run.categories],
            tag("td", score(run.score), class_="score"),
        )
        for run in bench.runs
    ]
    return tag(
        "table",
        tag("caption", "Points by category"),
        tag("thead", tag("tr", *groups), tag("tr", *names)),
        tag("tbody", *rows),
        class_="table heatmap",
    )


def smoke_section(runs: Sequence[Run]) -> Safe:
    headings = ["Run", *[label for _, label in SMOKE_CHECKS], "Errors", "Shipped tests"]
    rows = [_smoke_row(run) for run in runs]
    intro = tag("p", "Each app was booted against a mock Ollama server.")
    return section(
        "smoke",
        "Live smoke gate",
        intro,
        table("Checks by run", headings, rows, kind="smoke"),
    )


def efficiency_section(runs: Sequence[Run]) -> Safe:
    scale = max((run.efficiency.total_tokens or 0 for run in runs), default=0)
    rows = [_efficiency_row(run, scale) for run in runs]
    intro = tag(
        "p",
        "Token counts, time and nudges come from the efficiency ledger "
        "and stay out of the score.",
    )
    return section(
        "efficiency",
        "Efficiency and autonomy",
        intro,
        table(
            "Cost by run",
            [
                "Run",
                "Entrant",
                "Tokens",
                "Composition",
                "Cache hit",
                "Wall time",
                "Nudges",
                "Points per 1M tokens",
            ],
            rows,
            kind="efficiency",
        ),
        tag("h3", "Score by tokens"),
        charts.scatter(runs),
    )


def rubric_section(bench: Bench) -> Safe:
    tiers = [
        table(
            tier.label,
            ["Category", "Weight", "Items"],
            [_rubric_row(c) for c in tier.categories],
            kind="rubric",
        )
        for tier in bench.tiers
    ]
    return section(f"rubric-{bench.name}", f"Rubric: chat-{bench.name}", *tiers)


def run_link(run: Run) -> Safe:
    return tag("a", run.name, href=f"runs/{run.name}.html")


def _leaderboard_row(run: Run, app_runs: set[str] | frozenset[str] = frozenset()) -> Safe:
    gap = tag("small", f"{num(run.trail)} behind the leader") if run.trail else ""
    ui_link = tag("a", "Live UI", href=f"apps/{run.name}/", class_="badge ok") if run.name in app_runs else ""
    run_cell = join([run_link(run), " ", ui_link]) if ui_link else run_link(run)
    return tag(
        "tr",
        tag("td", str(run.rank), class_="rank"),
        tag("th", run_cell, scope="row"),
        tag("td", run.efficiency.entrant or MISSING),
        tag("td", score(run.score), tag("br") if gap else "", gap, class_="score"),
        tag("td", charts.score_bar(run), class_="bar-cell"),
        tag("td", smoke_badge(run.status)),
    )


def _cell(run: Run, category) -> Safe:
    detail = (
        f"{run.name}, {category.name}: {category.earned} of {category.max} item points, "
        f"{num(category.points)} of {num(category.weight)} score points"
    )
    points = f"{num(category.points)}/{num(category.weight)}"
    return tag(
        "td",
        points,
        class_="cell",
        style=f"--fill: {category.fraction:.3f}",
        title=detail,
    )


def _smoke_row(run: Run) -> Safe:
    smoke = run.smoke
    cells = [
        tag("td", check(getattr(smoke, name) if smoke else None))
        for name, _ in SMOKE_CHECKS
    ]
    errors = (
        None if smoke is None else len(smoke.console_errors) + len(smoke.page_errors)
    )
    cells.append(tag("td", MISSING if errors is None else str(errors), class_="num"))
    cells.append(
        tag("td", _shipped_tests(run), title=smoke.tests_detail if smoke else None)
    )
    return tag("tr", tag("th", run_link(run), scope="row"), *cells)


def _shipped_tests(run: Run) -> object:
    """Whether the run's own test suite ran during the smoke gate."""
    smoke = run.smoke
    if not smoke or not smoke.tests_ran:
        return "not declared"
    passed = smoke.tests_passed is True
    return badge("pass" if passed else "fail", "passed" if passed else "failed")


def _efficiency_row(run: Run, scale: int) -> Safe:
    e = run.efficiency
    rate = e.points_per_million(run.score)
    bar = charts.token_bar(e, scale) if scale else ""
    return tag(
        "tr",
        tag("th", run_link(run), scope="row"),
        tag("td", e.entrant or MISSING),
        tag("td", thousands(e.total_tokens), class_="num"),
        tag("td", bar, class_="bar-cell"),
        tag("td", percent(e.cache_hit_pct), class_="num"),
        tag("td", e.wall_time or MISSING),
        tag("td", MISSING if e.nudges is None else str(e.nudges), class_="num"),
        tag("td", num(rate), class_="num"),
    )


def _rubric_row(category) -> Safe:
    items = tag(
        "ul",
        *[
            tag("li", tag("span", str(i.points), class_="item-points"), i.label)
            for i in category.items
        ],
    )
    return tag(
        "tr",
        tag("th", category.name, scope="row"),
        tag("td", num(category.weight), class_="num"),
        tag("td", items),
    )


def _listing(runs: Sequence[Run]) -> Safe:
    """Run links joined the way prose joins names: a, b and c."""
    links = [run_link(run) for run in runs]
    if len(links) < 3:
        return join(links, " and ")
    return join([join(links[:-1], ", "), links[-1]], " and ")
