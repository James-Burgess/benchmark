"""Load the judge of one benchmark, so the site quotes it instead of copying it."""

from __future__ import annotations

import importlib.util
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from errors import DashboardError


@dataclass(frozen=True)
class Judge:
    """The parts of a benchmark's scorecard that the dashboard shows."""

    tier_labels: dict[int, str]
    gate_cap: float


def load(bench: str, root: Path) -> Judge:
    """Import ``chat-<bench>/audit/scorecard.py`` from ``root``."""
    relative = Path(f"chat-{bench}") / "audit" / "scorecard.py"
    if not (root / relative).is_file():
        raise DashboardError(f"no judge at {relative}")
    module = _import(root / relative, bench)
    labels = getattr(module, "TIER_LABELS", None)
    if not isinstance(labels, dict) or bench not in labels:
        raise DashboardError(f"judge at {relative} has no tier labels for '{bench}'")
    cap = getattr(module, "RUNTIME_GATE_CAP", None)
    if not isinstance(cap, (int, float)):
        raise DashboardError(f"judge at {relative} defines no RUNTIME_GATE_CAP")
    return Judge(dict(labels[bench]), float(cap))


def _import(path: Path, bench: str) -> ModuleType:
    name = f"benchmark_judge_{re.sub(r'\W', '_', bench)}"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
