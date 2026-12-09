# Dashboard handoff

## Where this work lives

- Worktree: `/home/jimmy/.local/share/opencode/worktree/a48021/dashboard`
- Branch: `dashboard` (based on `chat-simple/audit-v1`, commit `a3d8318`)
- Session working directory was moved to the worktree.
- All changes are uncommitted (`dashboard/` is currently untracked).
- No commits or pushes were made.

## Goal

Build a GitHub Pages-hosted scoring dashboard for the benchmark repo.

Per the agreed spec (`dashboard/DESIGN.md`):

- publish from committed score data (`chat-*/audit/results/*.json` and `chat-*/audit/efficiency.json`);
- provide a manually triggered drift job that re-scores runs from source and reports drift;
- keep the dashboard stdlib-only Python, rendered as static HTML/CSS/SVG.

## Spec

- Approved design/spec: `dashboard/DESIGN.md`
- Planned output: `python3 dashboard/build.py` emits `dashboard/dist/`
- Planned workflow: `.github/workflows/pages.yml` (`build`/`deploy` on push to `master`/`dashboard`; manual `drift` job with boolean input, read-only permissions)
- Planned B1 rule change: relax for infra PRs that touch no `results/` (in `chat-simple/audit/audit_rules.py`, `chat-simple/audit/CRITERIA.md`, `chat-simple/audit/test_audit_rules.py`)

## What is implemented

Passing, stdlib-only modules under `dashboard/`:

- `errors.py` - `DataError`
- `fixtures.py` - shared test builders (`report`, `smoke`, `fits_ask`, `no_mistakes`, `ledger_entry`)
- `collect.py` - loads score reports and efficiency ledger into `Bundle`/`Report`
- `judge.py` - loads benchmark judge metadata (`RUNTIME_GATE_CAP`, `TIER_LABELS`)
- `validate.py` - report/rubric invariant checks (build must enforce)
- `model.py` - view model (`Site/Bench/Run/Tier/Category/Item/Smoke/Efficiency`, `build()`, `smoke_status()`)
- `markup.py` - HTML escaping/tag/page helpers
- `htmlcheck.py` - test helper for well-formed HTML/SVG, element/text extraction
- `charts.py` - inline SVG charts (`score_bar`, `token_bar`, `scatter`)
- `layout.py` - shared page shell/sections/tables/badges
- `index_page.py` - index page rendering
- `run_page.py` - per-run page rendering
- `test_collect.py`, `test_judge.py`, `test_validate.py`, `test_model.py`, `test_markup.py`, `test_charts.py`, `test_pages.py`

## Verification status

All existing dashboard tests pass from the worktree:

```sh
python3 -m unittest discover -s dashboard
```

Result at handoff: `Ran 140 tests ... OK` (includes page tests).

Earlier targeted suites also passed during implementation:

```sh
python3 -m unittest discover -s dashboard -p 'test_collect.py'
python3 -m unittest discover -s dashboard -p 'test_judge.py'
python3 -m unittest discover -s dashboard -p 'test_validate.py'
python3 -m unittest discover -s dashboard -p 'test_model.py'
python3 -m unittest discover -s dashboard -p 'test_markup.py'
python3 -m unittest discover -s dashboard -p 'test_charts.py'
python3 -m unittest discover -s dashboard -p 'test_pages.py'
```

Real committed data check (from earlier in this session): `chat-simple` data validates/models as 4 runs ranked `yaah-dsf-02` 89.4, `agy-neon-high` 87.0, `yaas-0001` 78.6, `yaah-beam-free-01` 45.3.

## Notes on page-layer fixes made during implementation

`dashboard/test_pages.py` was incomplete/broken at checkpoint time (ended mid-file with a placeholder). It was completed to match `dashboard/DESIGN.md` intent and then used to drive the page implementation.

Small implementation adjustments made to satisfy the tests and avoid runtime errors:

- `charts.token_bar()` accepts `scale: int | None` and renders a "not recorded" bar when composition/scale is missing; `run_page` only renders the composition chart when `efficiency.total_tokens` is present. This fixes a division-by-`None` when a ledger entry has token parts but no total.
- Index smoke table cells wrap each check in its own `<td>` (the spec example implied this; the first pass emitted bare badges).
- `charts.scatter()` omits axis ticks/frame clutter for the empty case and uses a compact "N run/runs" title; `_tokens()` keeps decimals for small counts.
- `htmlcheck.py` gained `text_of()` for readable text assertions.
- The "escape everything a report says" index test was made concrete by putting script-like text in a field the index actually renders (entrant), because the index does not render rubric evidence/note fields.

These are pragmatic fixes; review them against the architect's preferred behavior before building on them.

## Not done yet (per spec / next move)

1. **Build/output layer**
   - `dashboard/build.py` + `dashboard/test_build.py`
   - emit `dashboard/dist/index.html`, `dashboard/dist/style.css`, `dashboard/dist/runs/<name>.html`, `dashboard/dist/.nojekyll`
   - enforce validation (`validate_report`) during build
   - `dashboard/README.md` and `dashboard/.gitignore` (`dist/`, cache) as needed

2. **Drift**
   - `dashboard/drift.py`, `dashboard/drift_source.py`, `dashboard/drift_compare.py`, `dashboard/drift_report.py` and tests
   - compare committed vs re-scored signals; report drift (manual job)

3. **Repo wiring**
   - `Makefile` targets (`dashboard`, `dashboard-serve` / as spec'd)
   - `.github/workflows/pages.yml` (build/deploy + manual drift job, read-only permissions)
   - root/audit README updates as needed by spec

4. **Audit rule change (B1)**
   - update `chat-simple/audit/audit_rules.py`, `chat-simple/audit/CRITERIA.md`, `chat-simple/audit/test_audit_rules.py`
   - relax B1 for infra PRs that touch no `results/`

5. **Style asset**
   - `dashboard/style.css` is not yet written (pages link to `style.css`, but no stylesheet exists in `dashboard/` yet). This is required before the built site is usable.

## Suggested next commands

```sh
cd /home/jimmy/.local/share/opencode/worktree/a48021/dashboard
python3 -m unittest discover -s dashboard
# then implement style/build/drift/workflow/B1 per dashboard/DESIGN.md
```

## Files to read first

- `dashboard/DESIGN.md` - source of truth for remaining work
- `dashboard/test_pages.py` - current page contract
- `dashboard/index_page.py`, `dashboard/run_page.py`, `dashboard/layout.py`, `dashboard/charts.py` - rendering
- `dashboard/model.py`, `dashboard/validate.py`, `dashboard/collect.py` - data/model/validation
- `chat-simple/audit/audit_rules.py` and `chat-simple/audit/test_audit_rules.py` - B1 change target
