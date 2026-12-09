"""Invariants every committed report must satisfy before the site publishes it."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from collect import Report
from errors import DashboardError
from judge import Judge

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
FIELDS = ("score", "bench", "categories")
CATEGORY_FIELDS = ("id", "name", "tier", "weight", "earned", "max", "points", "items")
COUNTS = ("weight", "earned", "max", "points")
ITEM_FIELDS = ("label", "points", "earned")
EPSILON = 1e-9


def report_problems(report: Report, gate_cap: float) -> list[str]:
    """Return every rule the report breaks, as sentences."""
    data = report.data
    if not isinstance(data, dict):
        return ["report is not an object"]
    problems = [f"missing '{key}'" for key in FIELDS if key not in data]
    if problems:
        return problems
    if not isinstance(data["categories"], list):
        return ["'categories' is not a list"]
    per_category = [
        _category_problems(c, f"category {n}")
        for n, c in enumerate(data["categories"], 1)
    ]
    problems += [p for found, _ in per_category for p in found]
    raw = _raw_points(per_category)
    if raw is not None:
        expected = round(raw, 1)
        problems += _score_problems(data, expected, gate_cap)
        total = sum(c["weight"] for c in data["categories"])
        if total != 100:
            problems.append(f"category weights sum to {total}, not 100")
    if data["bench"] != report.bench:
        problems.append(
            f"filed under chat-{report.bench} but scored with the {data['bench']} judge"
        )
    if not SAFE_NAME.fullmatch(report.name):
        problems.append(f"run name '{report.name}' is not a safe file name")
    return problems


def rubric(report: Report) -> tuple:
    """Fingerprint of the rubric a report was scored with."""
    data = report.data if isinstance(report.data, dict) else {}
    categories = data.get("categories") or []
    return tuple(
        (
            c.get("id"),
            c.get("name"),
            c.get("tier"),
            c.get("weight"),
            tuple((i.get("label"), i.get("points")) for i in c.get("items") or []),
        )
        for c in categories
    )


def rubric_problems(reports: Sequence[Report]) -> list[str]:
    """Runs of one benchmark must have been scored with the same rubric."""
    first_of: dict[str, Report] = {}
    problems = []
    for report in reports:
        first = first_of.setdefault(report.bench, report)
        if first is report:
            continue
        difference = _rubric_difference(rubric(first), rubric(report))
        if difference:
            problems.append(
                f"'{first.name}' and '{report.name}' disagree on the rubric: "
                f"{difference}"
            )
    return problems


def validate(reports: Sequence[Report], judges: Mapping[str, Judge]) -> None:
    """Raise one error naming every run and every rule it breaks."""
    lines = []
    for report in reports:
        cap = judges[report.bench].gate_cap
        lines += [f"{report.name}: {p}" for p in report_problems(report, cap)]
    lines += rubric_problems(reports)
    if lines:
        bullets = "\n".join(f"  - {line}" for line in lines)
        raise DashboardError(f"invalid score files:\n{bullets}")


def _score_problems(data: dict, expected: float, cap: float) -> list[str]:
    score = data["score"]
    if "gate_failed" not in data:
        if not _close(score, expected):
            return [f"score {score} does not match its categories ({expected})"]
        if "raw_score" in data:
            return ["an uncapped report carries a raw score"]
        return []
    if "raw_score" not in data:
        return ["a capped report carries no raw score"]
    raw_score = data["raw_score"]
    problems = []
    if not _close(raw_score, expected):
        problems.append(
            f"raw score {raw_score} does not match its categories ({expected})"
        )
    if not _close(score, min(raw_score, cap)):
        problems.append(
            f"capped score {score} is not the lower of raw score {raw_score} "
            f"and the cap {_plain(cap)}"
        )
    return problems


def _category_problems(category: object, where: str) -> tuple[list[str], float | None]:
    """Problems in one category, and its raw points when they can be computed."""
    if not isinstance(category, dict):
        return [f"{where} is not an object"], None
    missing = [key for key in CATEGORY_FIELDS if key not in category]
    if missing:
        return [f"{where} is missing {', '.join(missing)}"], None
    items = category["items"]
    if not isinstance(items, list):
        return [f"{where} has no list of items"], None
    if not all(_is_number(category[key]) for key in COUNTS):
        return [f"{where} has non-numeric {', '.join(COUNTS)}"], None
    problems = _item_problems(items, where)
    if problems:
        return problems, None
    top = sum(item["points"] for item in items)
    earned = sum(item["earned"] for item in items)
    weight = category["weight"]
    if top != category["max"]:
        problems.append(
            f"{where}: max {category['max']} is not the sum of its item points ({top})"
        )
    if earned != category["earned"]:
        problems.append(
            f"{where}: earned {category['earned']} is not the sum of its "
            f"item earnings ({earned})"
        )
    raw = weight * earned / top if top else 0.0
    if not _close(category["points"], round(raw, 2)):
        problems.append(
            f"{where}: points {category['points']} do not follow from weight "
            f"{weight}, earned {earned} and max {top}"
        )
    if not top:
        problems.append(f"{where} has no item points")
    return problems, raw


def _item_problems(items: list, where: str) -> list[str]:
    problems = []
    for n, item in enumerate(items, 1):
        at = f"{where} item {n}"
        if not isinstance(item, dict):
            problems.append(f"{at} is not an object")
        elif [key for key in ITEM_FIELDS if key not in item]:
            problems.append(f"{at} is missing a field")
        elif not all(_is_number(item[key]) for key in ITEM_FIELDS[1:]):
            problems.append(f"{at} has non-numeric points or earned")
        elif item["earned"] not in (0, item["points"]):
            problems.append(
                f"{at} ('{item['label']}') earns {item['earned']} of {item['points']}"
            )
    return problems


def _rubric_difference(first: tuple, other: tuple) -> str:
    ids = [[c[0] for c in categories] for categories in (first, other)]
    if ids[0] != ids[1]:
        return f"categories {ids[0]} against {ids[1]}"
    for a, b in zip(first, other):
        for field, index in (("name", 1), ("tier", 2), ("weight", 3)):
            if a[index] != b[index]:
                return f"category '{a[0]}' differs in {field}"
        labels = [[i[0] for i in c[4]] for c in (a, b)]
        if labels[0] != labels[1]:
            return f"category '{a[0]}' lists items {labels[0]} against {labels[1]}"
        if [i[1] for i in a[4]] != [i[1] for i in b[4]]:
            return f"category '{a[0]}' gives its items different points"
    return ""


def _raw_points(per_category: list[tuple[list[str], float | None]]) -> float | None:
    if not per_category or any(raw is None for _, raw in per_category):
        return None
    return sum(raw for _, raw in per_category)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _close(a: object, b: object) -> bool:
    return _is_number(a) and abs(a - b) < EPSILON


def _plain(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)
