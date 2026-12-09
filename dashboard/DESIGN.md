# Scoring dashboard

A static site on GitHub Pages that renders every committed benchmark score,
plus a manual job that re-scores each run from source and reports whether the
committed score still holds.

## Questions it answers

1. What did each run score, and where did it lose points? The site reads this
   from committed JSON, so pushing a score file updates the site.
2. Does a committed score still match its source? The drift job answers this
   when you ask for it.

## Decisions

| Question | Decision | Reason |
|---|---|---|
| Base branch | `dashboard`, cut from `chat-simple/audit-v1` | That branch holds the audit and the scores. |
| Published data | `chat-*/audit/results/*.json`, `efficiency.json` | A new run appears when its score file is pushed. |
| Rendering | Python writes HTML and inline SVG | No runtime dependency, and `unittest` covers every view. |
| Deployment | GitHub Actions on push to `master` or `dashboard` | You get a live URL before the merge. |
| Drift check | Manual dispatch with a `drift` input | The job executes model-written code. |
| Python version | 3.12 or newer | The drift job extracts archives with `tarfile` safety filters. |

## Layout

```
dashboard/
  build.py          CLI: collect, validate, model, render, write dist/
  collect.py        loads score files and efficiency ledgers
  validate.py       invariants a deploy must satisfy
  model.py          view model: rank, tier rollups, lost points, smoke status
  judge.py          loads a benchmark's scorecard module for tier names
  markup.py         escaping, page shell, small element helpers
  charts.py         inline SVG: score bars, token bars, scatter
  index_page.py     leaderboard, heatmap, smoke gate, efficiency, rubric
  run_page.py       one page per run
  style.css         the single stylesheet, copied to dist/
  drift.py          CLI: resolve, prepare, smoke, score, compare, report
  drift_source.py   git lookup, archive extraction, install and build commands
  drift_compare.py  diff of committed against re-scored signals
  drift_report.py   markdown and JSON reports
  test_*.py         unit, functional, drift and end-to-end tests
  README.md  DESIGN.md  .gitignore
.github/workflows/pages.yml
Makefile
```

`markup.py` replaces the `html.py` name from the approved design. A module
called `html.py` would shadow the standard library's `html` module, which it
needs for escaping.

`dashboard/.gitignore` ignores `dist/`, `__pycache__/` and `*.pyc`, the same
entries as `chat-simple/audit/.gitignore` plus the build output.

## Build

```
python3 dashboard/build.py [--root ROOT] [--out DIR] [--ref REF]
```

- `--root` is the repository root and defaults to the parent of `dashboard/`.
- `--out` defaults to `dashboard/dist`. The build deletes it, then writes
  `index.html`, `style.css` and `runs/<run>.html`.
- `--ref` labels the footer with the commit that was built, for example
  `master@a1b2c3d`. Without `--ref` the build reads `GITHUB_REF_NAME` and
  `GITHUB_SHA`. With neither, the footer carries no commit label.
- Two builds of the same input write identical bytes. No timestamps.
- The build exits 1 and prints the reason when validation fails.

### collect

- Reads every `root/chat-*/audit/results/*.json`, sorted by path. The file stem
  is the run name and the directory gives the benchmark.
- Merges every `root/chat-*/audit/efficiency.json` into one ledger keyed by run
  name. A run with no ledger entry has no efficiency data.
- Fails when two score files share a run name, or when one run name appears in
  two ledgers.

### validate

Each report must satisfy all of these, or the build fails:

- `score` equals `round(sum(weight * earned / max), 1)` over its categories.
- A capped report also carries `raw_score` equal to that sum and a `gate_failed`
  reason. The cap comes from the judge's `RUNTIME_GATE_CAP`.
- Category weights sum to 100.
- For each category, `max` is the sum of its item points, `earned` is the sum
  of its item earnings, and `points` is `round(weight * earned / max, 2)`.
- An item earns either 0 or its full points.
- `bench` agrees with the directory the file sits in.
- The run name matches `[A-Za-z0-9][A-Za-z0-9._-]*`, so it is safe as a file
  name.

Across reports, all runs of one benchmark must share one rubric: the same
categories in the same order, with the same ids, names, tiers, weights and
items. A judge change that nobody re-scored fails the build, and the message
names the runs that disagree.

### model

- Runs are ranked per benchmark by score, then by name, using competition
  ranking.
- A tier's points and weight are the sums over its categories.
- A missed item costs `weight * item_points / category_max` points. This is
  the number `FINDINGS.md` quotes.
- Smoke status is one of:
  - `pass`: the boot and chat gates hold and the report lists no console or
    page errors.
  - `warn`: both gates hold and one of these fails: models, reload, offline or
    shipped tests. A non-zero error count also warns.
  - `fail`: a gate fails or the judge capped the score.
  - `none`: the report carries no smoke block.
- Efficiency values come from the ledger as recorded. The model adds points per
  million tokens, `score / (total_tokens / 1e6)`, when the ledger has a token
  count. It draws a token composition only when the ledger has all three of
  uncached input, cached input and output tokens.

## Pages

All links are relative, so the site works at
`james-burgess.github.io/benchmark/` and from a local file.

### Index page

- Summary: runs per benchmark, leader, mean score, most points per million
  tokens.
- Leaderboard per benchmark: rank, run, entrant, score, a bar split into earned
  and lost points by tier, smoke status.
- Heatmap per benchmark: one row per run, one column per category, grouped by
  tier. Each cell shows `points/weight` and its fill follows the fraction of
  item points earned.
- Smoke gate table: boot, models, chat, reload, offline, console errors and
  shipped tests for every run.
- Efficiency: token composition bar, cache hit, wall time, nudges and points
  per million tokens per run, plus a scatter of score against total tokens.
- Rubric: tiers, categories with weights, and items with their relative points.

### Run page

- Score with rank, entrant, any cap, warning or note.
- Smoke gate results with console and page errors.
- Static metrics from the report.
- Efficiency from the ledger.
- Where the points went: missed items sorted by points lost.
- Every rubric item, marked earned or missed, with its `file:line` evidence.

Every chart has a table with the same numbers, and every SVG carries a title.

### Visual constraints

- System fonts and no external assets, so the site makes one same-origin
  request for its stylesheet.
- Light and dark palettes through `prefers-color-scheme`, both at WCAG AA
  contrast.
- Layouts hold from 360 pixels wide upwards. Tables scroll inside their own
  container on narrow screens.
- Colour never carries meaning on its own. Every coloured cell and badge also
  states its value in text.

## Workflow

`.github/workflows/pages.yml` runs on push to `master` or `dashboard` and on
manual dispatch with a boolean `drift` input.

| Job | Runs when | Permissions | Steps |
|---|---|---|---|
| `build` | Not a drift dispatch | `contents: read` | `make test`, then `make site`, then upload `dashboard/dist` |
| `deploy` | Not a drift dispatch, after `build` | `contents: read`, `pages: write`, `id-token: write` | `actions/deploy-pages@v4` |
| `drift` | A drift dispatch | `contents: read` | `python3 dashboard/drift.py --out "$RUNNER_TEMP/drift"`, step summary, artifact |

- Every job checks out with `persist-credentials: false`.
- The `build` job installs Playwright and Chromium before it runs the tests.
- Only `deploy` can write to Pages. The workflow pins the action majors it uses:
  checkout, setup-python and setup-node at v7, upload-pages-artifact and
  deploy-pages at v4, upload-artifact at v7.

## Drift job

```
python3 dashboard/drift.py [--root ROOT] [--out DIR] [--run NAME] [--skip-browser]
```

`--run NAME` restricts the job to the named runs.

For each committed run, in order:

1. **Resolve the source.** `results/<run>/` in the current checkout wins. If it
   is absent, the job lists `refs/remotes/origin/*`, tries `origin/master`
   first and the rest alphabetically, and takes the first ref that carries the
   directory. The report records the ref and SHA it scored, plus every other
   candidate. A run with no source anywhere is `missing`.
2. **Extract.** `git archive` writes the committed tree into a temporary
   directory. Uncommitted changes never take part.
3. **Prepare.** When `package.json` declares dependencies, the job runs
   `npm ci` if `package-lock.json` exists and `npm install` otherwise. When a
   `build` script is declared, it runs `npm run build`.
4. **Smoke.** `chat-<bench>/audit/smoke.py` boots the app against mock Ollama.
5. **Score.** `chat-<bench>/audit/scorecard.py` scores it with that smoke
   report and the benchmark's prompt fixture.
6. **Compare.** The job diffs these signals against the committed report:
   - score, raw score and the cap reason
   - points for each category
   - earned points for each item
   - boot, chat, models, reload and offline flags, and whether shipped tests
     ran and passed
   - counts of console errors and page errors
   - every static metric

A run ends in one of four states:

| State | Meaning |
|---|---|
| `match` | Every signal agrees. |
| `drift` | At least one signal differs. The report lists path, committed and re-scored values. |
| `missing` | No ref carries the run's source. |
| `error` | A command failed or timed out, or the browser checks did not run in a run that asked for them. |

The job prints the markdown report and, with `--out`, writes
`drift-report.json` and `drift-report.md`. It exits 1 when any run drifted or
errored. Each install or build command may run for ten minutes, the smoke step
for five and the score step for two.

`--skip-browser` passes `--skip-browser` to `smoke.py`. The run then needs no
Chromium, and the four browser-only flags are left out of the comparison.

The job runs code written by models. It holds a read-only token, it never runs
on push or `pull_request`, and checkout leaves no credentials in the git
config.

## Audit rule B1

Today B1 fails any pull request that touches `.github/` or `dashboard/`. The
new rule has two halves:

- A pull request with a `results/<run>/` directory may still change only
  `results/`, `README.md` and the audit directories. An agent that submits a
  run cannot change CI or what the site publishes.
- A pull request with no results may change `dashboard/`, `.github/`, the audit
  directories, `Makefile` and `README.md`. It must change at least one path
  under `dashboard/`, `.github/` or an audit directory.

`CRITERIA.md` gets the matching text and `test_audit_rules.py` gets cases for
both halves.

## Tests

`make test` runs the audit suite and the dashboard suite. End-to-end tests skip
themselves when Playwright is not installed.

| Module | Claim it proves |
|---|---|
| `test_validate.py` | Each rule passes the four committed reports and fails a report that breaks it. |
| `test_model.py` | Ranking, tier rollups, lost points, smoke status and points per million tokens. |
| `test_markup.py` | Text from a report is escaped, and generated pages have balanced tags. |
| `test_charts.py` | Each chart scales to its data and carries a title. |
| `test_pages.py` | Each view shows the numbers and names it is given. |
| `test_build.py` | Building the committed results writes every page, ranks runs as `scorecard.py --leaderboard` does, and builds twice to identical bytes. |
| `test_drift_compare.py` | Equal reports match, and each differing signal appears in the diff. |
| `test_drift_source.py` | Source resolution prefers the checkout, then `origin/master`, then alphabetical order. Install and build commands follow the manifest. |
| `test_drift.py` | In a temporary git repository, a scored and committed app reports `match`. A change committed afterwards reports `drift` with the expected diff. |
| `test_e2e.py` | Served over HTTP, the index lists every run, each run page opens and links back, the stylesheet loads, and the browser console stays empty. The same checks pass when the pages open from `file://`. |

## Commands

| Command | Effect |
|---|---|
| `make test` | Audit suite and dashboard suite. |
| `make site` | Build `dashboard/dist`. |
| `make serve` | Build, then preview at `http://localhost:8000`. |
| `make drift` | Re-score every run and print the report. `DRIFT_ARGS` adds flags. |
| `make clean` | Delete `dashboard/dist` and `__pycache__` directories. |

## Documentation

- `dashboard/README.md` explains the build, the pages and the drift job.
- The root `README.md` gets a Dashboard section with the site URL.
- `chat-simple/audit/README.md` gets one sentence after its leaderboard
  command, pointing at the published dashboard.

## Out of scope

- Checks on pull requests.
- A view that compares two runs.
- JavaScript of any kind.
- A drift job that comments or opens issues.
- Hosting the run apps.

## Publishing

These steps belong to the repository owner:

1. Set the Pages source to GitHub Actions:
   `gh api -X POST repos/James-Burgess/benchmark/pages --input - <<< '{"build_type":"workflow"}'`
   A repository that already has a Pages site answers 409. Send the same body
   with `-X PUT` instead.
2. Push `dashboard` and open the pull request. That push deploys a preview to
   `https://james-burgess.github.io/benchmark/`.
3. Merge. Each later push to `master` deploys again.
4. Remove `dashboard` from the push trigger in `pages.yml`.
5. After the merge, the Actions tab offers the manual run with the `drift`
   input. GitHub enables manual dispatch only for workflows on the default
   branch.

A private repository can publish Pages only on a plan that includes it.
