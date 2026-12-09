"""The view model: what each run scored, how it ranks, and where it lost points."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from collect import Bundle, Report
from judge import Judge

PASS = "pass"
WARN = "warn"
FAIL = "fail"
NONE = "none"


@dataclass(frozen=True)
class Item:
    """One rubric item. ``cost`` is the score points the item is worth."""

    label: str
    points: int
    earned: int
    evidence: str
    cost: float


@dataclass(frozen=True)
class Category:
    """One rubric category with the items that divide its weight."""

    id: str
    name: str
    tier: int
    weight: float
    points: float
    earned: int
    max: int
    items: tuple[Item, ...]

    @property
    def fraction(self) -> float:
        """Share of the item points earned, from 0 to 1."""
        return self.earned / self.max if self.max else 0.0


@dataclass(frozen=True)
class Tier:
    """The categories of one rubric tier, with their points added up."""

    number: int
    label: str
    weight: float
    points: float
    categories: tuple[Category, ...]


@dataclass(frozen=True)
class Smoke:
    """Live smoke results. ``None`` marks a check that did not run."""

    boot: bool | None = None
    models: bool | None = None
    chat: bool | None = None
    reload: bool | None = None
    offline: bool | None = None
    tests_ran: bool | None = None
    tests_passed: bool | None = None
    console_errors: tuple[str, ...] = ()
    page_errors: tuple[str, ...] = ()
    tests_detail: str = ""


@dataclass(frozen=True)
class Efficiency:
    """Token, time and autonomy figures from the efficiency ledger."""

    entrant: str = ""
    total_tokens: int | None = None
    uncached_input: int | None = None
    cached_input: int | None = None
    output: int | None = None
    cache_hit_pct: float | None = None
    wall_time: str = ""
    steps: int | None = None
    tool_calls: int | None = None
    nudges: int | None = None
    notes: str = ""
    recorded: bool = False

    @classmethod
    def from_entry(cls, entry: dict | None) -> Efficiency:
        """Read one ledger entry, or an empty record when the run has none."""
        entry = entry or {}
        return cls(
            entrant=str(entry.get("entrant") or ""),
            total_tokens=entry.get("total_tokens"),
            uncached_input=entry.get("uncached_input_tokens"),
            cached_input=entry.get("cached_input_tokens"),
            output=entry.get("output_tokens"),
            cache_hit_pct=entry.get("cache_hit_pct"),
            wall_time=str(entry.get("wall_time") or ""),
            steps=entry.get("steps"),
            tool_calls=entry.get("tool_calls"),
            nudges=entry.get("human_nudges"),
            notes=str(entry.get("notes") or ""),
            recorded=bool(entry),
        )

    def points_per_million(self, score: float) -> float | None:
        """Score points per million tokens, or None without a token count."""
        if not self.total_tokens:
            return None
        return score / (self.total_tokens / 1_000_000)

    @property
    def parts(self) -> tuple[int, int, int] | None:
        """Uncached input, cached input and output tokens, when all are recorded."""
        parts = (self.uncached_input, self.cached_input, self.output)
        return None if any(part is None for part in parts) else parts

    @property
    def composition(self) -> tuple[float, float, float] | None:
        """Shares of uncached input, cached input and output tokens."""
        parts = self.parts
        total = sum(parts) if parts else 0
        return tuple(part / total for part in parts) if total else None


@dataclass(frozen=True)
class Run:
    """One run as the pages show it."""

    name: str
    bench: str
    rank: int
    score: float
    raw_score: float | None
    gate_failed: str | None
    warning: str
    note: str
    tiers: tuple[Tier, ...]
    smoke: Smoke | None
    status: str
    metrics: Mapping[str, object]
    efficiency: Efficiency
    lost: tuple[tuple[Category, Item], ...]
    trail: float = 0.0

    @property
    def categories(self) -> tuple[Category, ...]:
        return tuple(c for t in self.tiers for c in t.categories)


@dataclass(frozen=True)
class Bench:
    """Every run of one benchmark, ranked, and the rubric they share."""

    name: str
    runs: tuple[Run, ...]
    tiers: tuple[Tier, ...]

    @property
    def leader(self) -> Run:
        return self.runs[0]

    @property
    def mean(self) -> float:
        return sum(run.score for run in self.runs) / len(self.runs)

    @property
    def most_efficient(self) -> Run | None:
        """The run that earned most points per million tokens."""
        rates = [
            (run.efficiency.points_per_million(run.score), run) for run in self.runs
        ]
        known = [rate for rate in rates if rate[0] is not None]
        return max(known)[1] if known else None


@dataclass(frozen=True)
class Site:
    """Every benchmark and its runs."""

    benches: tuple[Bench, ...]

    @property
    def runs(self) -> tuple[Run, ...]:
        return tuple(run for bench in self.benches for run in bench.runs)


def build(bundle: Bundle, judges: Mapping[str, Judge]) -> Site:
    """Rank and group every report, with its ledger entry attached."""
    grouped: dict[str, list[Report]] = {}
    for report in bundle.reports:
        grouped.setdefault(report.bench, []).append(report)
    benches = tuple(
        _bench(name, reports, judges[name], bundle.ledger)
        for name, reports in sorted(grouped.items())
    )
    return Site(benches)


def smoke_status(smoke: Smoke | None, gate_failed: str | None) -> str:
    """Summarise the live smoke gate as pass, warn, fail or none."""
    if gate_failed:
        return FAIL
    if smoke is None:
        return NONE
    if smoke.boot is False or smoke.chat is False:
        return FAIL
    tests = smoke.tests_passed if smoke.tests_ran else None
    failed = any(
        check is False for check in (smoke.models, smoke.reload, smoke.offline, tests)
    )
    return WARN if failed or smoke.console_errors or smoke.page_errors else PASS


def smoke_from(data: object) -> Smoke | None:
    """Read a smoke block, or None when the run carries none."""
    if not isinstance(data, dict):
        return None
    return Smoke(
        boot=_flag(data.get("boot_ok")),
        models=_flag(data.get("models_ok")),
        chat=_flag(data.get("chat_ok")),
        reload=_flag(data.get("reload_ok")),
        offline=_flag(data.get("offline_ok")),
        tests_ran=_flag(data.get("tests_ran")),
        tests_passed=_flag(data.get("tests_passed")),
        console_errors=tuple(data.get("console_errors") or ()),
        page_errors=tuple(data.get("page_errors") or ()),
        tests_detail=str(data.get("tests_detail") or ""),
    )


def _bench(name: str, reports: list[Report], judge: Judge, ledger: dict) -> Bench:
    runs = tuple(
        _run(report, rank, judge.tier_labels, ledger)
        for rank, report in _ranked(reports)
    )
    top = runs[0].score
    runs = tuple(replace(run, trail=top - run.score) for run in runs)
    return Bench(name, runs, runs[0].tiers)


def _ranked(reports: list[Report]) -> list[tuple[int, Report]]:
    ordered = sorted(reports, key=lambda r: (-r.data["score"], r.name))
    ranked, best, rank = [], None, 0
    for report in ordered:
        score = report.data["score"]
        if score != best:
            best, rank = score, len(ranked) + 1
        ranked.append((rank, report))
    return ranked


def _run(report: Report, rank: int, labels: Mapping[int, str], ledger: dict) -> Run:
    data = report.data
    tiers = _tiers(data["categories"], labels)
    categories = tuple(c for t in tiers for c in t.categories)
    missed = ((c, i) for c in categories for i in c.items if not i.earned)
    smoke = smoke_from(data.get("smoke"))
    gate_failed = data.get("gate_failed") or None
    return Run(
        name=report.name,
        bench=report.bench,
        rank=rank,
        score=data["score"],
        raw_score=data.get("raw_score"),
        gate_failed=gate_failed,
        warning=str(data.get("warning") or ""),
        note=str(data.get("note") or ""),
        tiers=tiers,
        smoke=smoke,
        status=smoke_status(smoke, gate_failed),
        metrics=data.get("metrics") if isinstance(data.get("metrics"), dict) else {},
        efficiency=Efficiency.from_entry(ledger.get(report.name)),
        lost=tuple(sorted(missed, key=lambda ci: -ci[1].cost)),
    )


def _tiers(categories: list[dict], labels: Mapping[int, str]) -> tuple[Tier, ...]:
    by_number: dict[int, list[Category]] = {}
    for data in categories:
        by_number.setdefault(data["tier"], []).append(_category(data))
    return tuple(
        Tier(
            number=number,
            label=labels.get(number, f"Tier {number}"),
            weight=sum(c.weight for c in found),
            points=sum(c.points for c in found),
            categories=tuple(found),
        )
        for number, found in sorted(by_number.items())
    )


def _category(data: dict) -> Category:
    weight, top = data["weight"], data["max"]
    items = tuple(
        Item(
            label=i["label"],
            points=i["points"],
            earned=i["earned"],
            evidence=i.get("evidence") or "",
            cost=weight * i["points"] / top if top else 0.0,
        )
        for i in data["items"]
    )
    return Category(
        id=data["id"],
        name=data["name"],
        tier=data["tier"],
        weight=weight,
        points=data["points"],
        earned=data["earned"],
        max=top,
        items=items,
    )


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None
