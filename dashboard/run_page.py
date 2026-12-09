"""The run page: one run's score, where it lost points, and the evidence."""

from __future__ import annotations

import charts
from layout import badge, check, section, shell, smoke_badge, table
from markup import MISSING, Safe, join, num, percent, score, tag, thousands
from model import Bench, Run, Site

NAV = (
    ("Score", "#score"),
    ("Lost points", "#lost"),
    ("Smoke gate", "#smoke"),
    ("Metrics", "#metrics"),
    ("Efficiency", "#efficiency"),
    ("Rubric items", "#items"),
)
NOTICE_LABELS = {"cap": "Gate cap.", "warning": "Warning.", "note": "Note."}
SMOKE_LABELS = {
    "boot": "Serves the page",
    "models": "Lists installed models",
    "chat": "Streams a reply",
    "reload": "Keeps history after a reload",
    "offline": "Survives Ollama returning errors",
}
METRIC_LABELS = {
    "code_files": "Code files",
    "total_loc": "Lines of code",
    "app_js_ts_files": "App JS/TS modules",
    "frontend_js_ts_files": "Frontend JS/TS modules",
    "app_js_ts_loc": "App JS/TS lines",
    "largest_js_ts_file": "Largest JS/TS file",
    "largest_js_ts_loc": "Largest file, lines",
    "largest_js_ts_share_pct": "Largest file, share",
    "dependency_count": "Dependencies",
    "test_files_count": "Test files",
    "test_loc": "Test lines",
}
LEDGER_FACTS = (
    ("entrant", "Entrant"),
    ("total_tokens", "Tokens"),
    ("uncached_input", "Uncached input tokens"),
    ("cached_input", "Cached input tokens"),
    ("output", "Output tokens"),
    ("cache_hit_pct", "Cache hit"),
    ("wall_time", "Wall time"),
    ("steps", "Steps"),
    ("tool_calls", "Tool calls"),
    ("nudges", "Human nudges"),
)
COUNTS = (
    "total_tokens",
    "uncached_input",
    "cached_input",
    "output",
    "steps",
    "tool_calls",
    "nudges",
)


def render(
    run: Run,
    site: Site,
    footer: str = "",
    has_app: bool = False,
    screenshots: tuple[str, ...] = (),
) -> str:
    """Write the page for one run."""
    bench = next(b for b in site.benches if b.name == run.bench)
    parts = [
        _header(run, bench, has_app=has_app),
        *_notices(run),
    ]
    if screenshots:
        parts.append(_screenshots(run, screenshots))
    parts += [
        _lost(run),
        _smoke(run),
        _metrics(run),
        _efficiency(run),
        _items(run),
    ]
    main = join(parts, sep="\n")
    return shell(f"{run.name} · {score(run.score)}", main, NAV, depth=1, footer=footer)


def _screenshots(run: Run, screenshots: tuple[str, ...]) -> Safe:
    figs = [
        tag(
            "figure",
            tag("img", src=f"../screenshots/{run.name}/{name}", alt=f"{run.name} {name}"),
            tag("figcaption", name.removesuffix(".png")),
            class_="shot",
        )
        for name in screenshots
    ]
    return section("screenshots", "Screenshots", tag("div", *figs, class_="shots-grid"))


def _header(run: Run, bench: Bench, has_app: bool = False) -> Safe:
    crumbs = tag(
        "p",
        tag("a", "All runs", href="../index.html"),
        " › ",
        tag("code", f"chat-{run.bench}"),
        class_="crumbs",
    )
    rank = f"rank {run.rank} of {len(bench.runs)} in chat-{run.bench}"
    line = tag(
        "p",
        tag("strong", score(run.score), class_="score"),
        f" out of 100, {rank}. ",
        smoke_badge(run.status),
        class_="score-line",
    )
    ui_link = tag("p", tag("a", "Open Live UI →", href=f"../apps/{run.name}/", class_="badge ok")) if has_app else ""
    return tag(
        "header",
        crumbs,
        tag("h1", run.name),
        tag("p", run.efficiency.entrant or MISSING, class_="byline"),
        line,
        ui_link,
        class_="run-header",
        id="score",
    )


def _notices(run: Run) -> list[Safe]:
    notices = []
    if run.gate_failed:
        notices.append(_notice("cap", _cap_text(run)))
    if run.warning:
        notices.append(_notice("warning", run.warning))
    if run.note:
        notices.append(_notice("note", run.note))
    return notices


def _cap_text(run: Run) -> str:
    raw = run.raw_score
    if raw is not None and raw > run.score:
        return (
            f"Capped at {score(run.score)}. The raw score of {score(raw)} "
            f"was held back because {run.gate_failed}."
        )
    return f"The runtime gate failed: {run.gate_failed}."


def _notice(kind: str, text: str) -> Safe:
    return tag(
        "aside",
        tag("p", tag("strong", NOTICE_LABELS[kind]), f" {text}"),
        class_=f"notice notice-{kind}",
    )


def _lost(run: Run) -> Safe:
    if not run.lost:
        return section(
            "lost", "Where the points went", tag("p", "This run lost no points.")
        )
    total = sum(item.cost for _, item in run.lost)
    items = [
        tag(
            "li",
            tag("span", num(item.cost), class_="cost"),
            " points, ",
            category.name,
            ": ",
            item.label,
        )
        for category, item in run.lost
    ]
    return section(
        "lost",
        "Where the points went",
        tag("p", f"{num(total)} of 100 points lost."),
        tag("ol", *items, class_="lost"),
    )


def _smoke(run: Run) -> Safe:
    smoke = run.smoke
    rows = [
        _fact(label, check(getattr(smoke, name) if smoke else None))
        for name, label in SMOKE_LABELS.items()
    ]
    errors = []
    if smoke:
        errors = [f"console: {text}" for text in smoke.console_errors]
        errors += [f"page: {text}" for text in smoke.page_errors]
    listing = tag("ul", *[tag("li", text) for text in errors]) if errors else ""
    rows.append(_fact("Console and page errors", str(len(errors)), listing))
    rows.append(
        _fact("Shipped tests", _tests_word(smoke), smoke.tests_detail if smoke else "")
    )
    return section(
        "smoke",
        "Live smoke gate",
        table("Checks", ["Check", "Result", "Detail"], rows),
    )


def _tests_word(smoke) -> str:
    if not smoke or not smoke.tests_ran:
        return "not declared"
    return "passed" if smoke.tests_passed else "failed"


def _fact(label: str, result: object, detail: object = "") -> Safe:
    return tag(
        "tr", tag("th", label, scope="row"), tag("td", result), tag("td", detail)
    )


def _metrics(run: Run) -> Safe:
    rows = [
        _fact(
            METRIC_LABELS.get(key, key.replace("_", " ").capitalize()),
            _value(key, value),
        )
        for key, value in run.metrics.items()
    ]
    return section(
        "metrics",
        "Static metrics",
        table("Code as committed", ["Metric", "Value"], rows),
    )


def _value(key: str, value: object) -> str:
    if value is None:
        return MISSING
    if key.endswith("_pct"):
        return percent(value)
    if isinstance(value, int):
        return thousands(value)
    if isinstance(value, float):
        return num(value)
    return str(value)


def _efficiency(run: Run) -> Safe:
    e = run.efficiency
    if not e.recorded:
        return section(
            "efficiency",
            "Efficiency and autonomy",
            tag("p", "The efficiency ledger has no entry for this run."),
        )
    rows = [
        _fact(label, _ledger_value(field, getattr(e, field)))
        for field, label in LEDGER_FACTS
    ]
    rate = e.points_per_million(run.score)
    rate_text = MISSING if rate is None else f"{num(rate)} points per million tokens"
    rows.append(_fact("Points per million tokens", rate_text))
    if e.notes:
        rows.append(_fact("Notes", e.notes))
    blocks = [
        section(
            "efficiency",
            "Efficiency and autonomy",
            table("Ledger entry", ["Measure", "Value"], rows),
        )
    ]
    if e.composition and e.total_tokens:
        blocks += [tag("h3", "Token composition"), charts.token_bar(e, e.total_tokens)]
    return join(blocks, sep="\n")


def _ledger_value(field: str, value: object) -> str:
    if value is None or value == "":
        return MISSING
    if field == "cache_hit_pct":
        return percent(value)
    if field in COUNTS:
        return thousands(value)
    return str(value)


def _items(run: Run) -> Safe:
    blocks = []
    for tier in run.tiers:
        blocks.append(tag("h3", tier.label))
        for category in tier.categories:
            points = tag("small", f"{num(category.points)} of {num(category.weight)}")
            blocks.append(tag("h4", category.name, " ", points))
            items = [_item_line(item) for item in category.items]
            blocks.append(tag("ul", *items, class_="items"))
    return section("items", "Every rubric item", *blocks)


def _item_line(item) -> Safe:
    earned = bool(item.earned)
    state = "earned" if earned else "missed"
    return tag(
        "li",
        badge("pass" if earned else "missed", state),
        tag("span", num(item.cost), class_="cost"),
        tag("span", item.label, class_="label"),
        tag("code", item.evidence, class_="evidence") if item.evidence else "",
        class_=f"item item-{state}",
    )
