"""Build the static scoring dashboard into ``dashboard/dist/``."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

DASHBOARD_DIR = Path(__file__).resolve().parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

import collect  # noqa: E402
import index_page  # noqa: E402
import judge  # noqa: E402
import model  # noqa: E402
import run_page  # noqa: E402
import validate  # noqa: E402

DEFAULT_ROOT = DASHBOARD_DIR.parent
DEFAULT_OUT = DASHBOARD_DIR / "dist"
STYLE_PATH = DASHBOARD_DIR / "style.css"


def build_site(root: Path = DEFAULT_ROOT, out: Path = DEFAULT_OUT, footer: str = "") -> Path:
    """Collect, validate, and render the static dashboard into ``out``."""
    bundle = collect.collect(root)
    benches = sorted({report.bench for report in bundle.reports})
    judges = {bench: judge.load(bench, root) for bench in benches}
    validate.validate(bundle.reports, judges)
    site = model.build(bundle, judges)

    if out.exists():
        shutil.rmtree(out)
    runs_dir = out / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    (out / ".nojekyll").write_text("", encoding="utf-8")
    if STYLE_PATH.exists():
        shutil.copy2(STYLE_PATH, out / "style.css")

    app_runs = _bundle_apps(root, out, site.runs)
    screenshots = _bundle_screenshots(root, out, site.runs)

    (out / "index.html").write_text(
        index_page.render(site, footer=footer, app_runs=app_runs),
        encoding="utf-8",
    )
    for run in site.runs:
        (runs_dir / f"{run.name}.html").write_text(
            run_page.render(
                run,
                site,
                footer=footer,
                has_app=(run.name in app_runs),
                screenshots=screenshots.get(run.name, ()),
            ),
            encoding="utf-8",
        )
    return out


def _bundle_screenshots(root: Path, out: Path, runs: tuple) -> dict[str, tuple[str, ...]]:
    """Copy ``chat-<bench>/audit/screenshots/<run>/*.png`` into ``out/screenshots/<run>/``."""
    found: dict[str, tuple[str, ...]] = {}
    for run in runs:
        src = root / f"chat-{run.bench}" / "audit" / "screenshots" / run.name
        if not src.is_dir():
            continue
        pngs = sorted(p for p in src.glob("*.png") if p.is_file())
        if not pngs:
            continue
        dst = out / "screenshots" / run.name
        dst.mkdir(parents=True, exist_ok=True)
        for p in pngs:
            shutil.copy2(p, dst / p.name)
        found[run.name] = tuple(p.name for p in pngs)
    return found


def _bundle_apps(root: Path, out: Path, runs: tuple) -> set[str]:
    """Copy each run's static frontend (``dist/`` or ``public/``) into ``out/apps/<run>/``."""
    bundled: set[str] = set()
    for run in runs:
        run_dir = root / "results" / run.name
        src = next((run_dir / d for d in ("dist", "public") if (run_dir / d).is_dir()), None)
        if src is None:
            continue
        dst = out / "apps" / run.name
        shutil.copytree(src, dst)
        index = dst / "index.html"
        if index.is_file():
            text = index.read_text(encoding="utf-8")
            text = re.sub(r'((?:src|href)=["\'])/(?!/)', r'\1./', text)
            index.write_text(text, encoding="utf-8")
        bundled.add(run.name)
    return bundled


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the benchmark scoring dashboard.")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="Repository root.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output directory.")
    parser.add_argument("--footer", default="", help="Optional footer note.")
    args = parser.parse_args(argv)
    out = build_site(root=args.root, out=args.out, footer=args.footer)
    print(f"Built dashboard in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
