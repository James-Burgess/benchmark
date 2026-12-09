"""Read committed score files and efficiency ledgers from every benchmark audit."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from errors import DashboardError

AUDITS = "chat-*/audit"
SCORES = "results/*.json"
LEDGER = "efficiency.json"


@dataclass(frozen=True)
class Report:
    """One run's committed score, with the benchmark it is filed under."""

    name: str
    bench: str
    data: dict


@dataclass(frozen=True)
class Bundle:
    """Every report and the merged efficiency ledger."""

    reports: tuple[Report, ...]
    ledger: dict[str, dict]


def collect(root: Path) -> Bundle:
    """Load every score file and ledger below ``root``."""
    audits = sorted(root.glob(AUDITS))
    reports: dict[str, Report] = {}
    for audit in audits:
        bench = audit.parent.name.removeprefix("chat-")
        for path in sorted(audit.glob(SCORES)):
            report = Report(path.stem, bench, _read_json(path, root))
            if report.name in reports:
                other = reports[report.name].bench
                raise DashboardError(
                    f"run '{report.name}' is scored twice, "
                    f"under chat-{other} and chat-{bench}"
                )
            reports[report.name] = report
    return Bundle(
        tuple(reports[name] for name in sorted(reports)), _ledger(audits, root)
    )


def _ledger(audits: list[Path], root: Path) -> dict[str, dict]:
    ledger: dict[str, dict] = {}
    for audit in audits:
        path = audit / LEDGER
        if not path.is_file():
            continue
        entries = _read_json(path, root)
        if not isinstance(entries, dict):
            raise DashboardError(f"{path.relative_to(root)} is not an object")
        for name, entry in sorted(entries.items()):
            if not isinstance(entry, dict):
                shown = path.relative_to(root)
                raise DashboardError(f"{shown}: entry '{name}' is not an object")
            if name in ledger:
                raise DashboardError(f"run '{name}' is listed in two ledgers")
            ledger[name] = entry
    return ledger


def _read_json(path: Path, root: Path) -> object:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DashboardError(f"cannot read {path.relative_to(root)}: {exc}") from exc
