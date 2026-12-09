# Auditing `chat-simple` submissions

Everything needed to score, smoke-test, and compare `chat-simple` runs — plus
committed scores, live smoke results, GitHub Actions CI, and efficiency records
for every run so far.

```
.github/workflows/
  benchmark-audit.yml    GitHub Actions CI: unit tests, hygiene, scorecard,
                         live mock-Ollama smoke, screenshots, & @openhands dispatch
chat-simple/audit/
  README.md              this file - how to run it, how to add a run
  RUBRIC.md              the 100 points across 8 categories + runtime gate
  CRITERIA.md            PR hygiene rules (B1-B6 blocking, A1-A6 advisory)
  CHANGEABILITY.md       Stage 2 auth-mutation test & blind visual review protocol
  FINDINGS.md            what each entrant built, where it lost points, and cost
  ci_audit.py            GitHub Actions CI entrypoint (local git diff + sticky PR comment)
  scorecard.py           static judge, static code metrics, smoke gate & leaderboard
  smoke.py               live mock-Ollama smoke harness (HTTP + Playwright + npm test)
  audit_rules.py         blocking hygiene rules (B1-B6) and advisory rules (A1-A6)
  main.py                standalone cron automation for open PRs
  efficiency.json        separate token / cache / wall-time / autonomy ledger
  results/<run>.json     committed scores + metrics + live smoke evidence
  test_*.py              95+ unit tests
```

## GitHub Actions CI & OpenHands Stage 2 Dispatch

Every PR automatically runs [`.github/workflows/benchmark-audit.yml`](../../.github/workflows/benchmark-audit.yml)
with zero LLM cost:

1. **`audit-unit-tests`:** Runs all auditor unit tests (`unittest discover`).
2. **`pr-audit` (`ci_audit.py`):**
   - Evaluates PR hygiene (`B1–B6`, `A1–A6`) directly against the git diff.
   - Scores every touched `results/<run>/` with `scorecard.py`.
   - Boots each touched app against the local mock Ollama server (`smoke.py` +
     Playwright Chromium + `npm test`), uploads desktop/mobile screenshots as
     workflow artifacts, and upserts one sticky PR comment (`<!-- benchmark-pr-audit -->`).
   - Fails the check if hygiene returns `BLOCK` or a touched run fails the
     runtime smoke gate.
3. **`dispatch-openhands` (on-demand Stage 2):**
   - Add label `openhands:deep-review` or `openhands:auth-test` to a PR (or run
     `workflow_dispatch` with a PR number) to post a structured `@openhands`
     mention with the Stage 2 brief from [`CHANGEABILITY.md`](CHANGEABILITY.md).
   - Uses `secrets.OPENHANDS_DISPATCH_TOKEN` if configured, falling back to
     `secrets.GITHUB_TOKEN` (and `vars.OPENHANDS_MENTION`, defaulting to `@openhands`).

Run the exact same CI audit locally against any branch before pushing:

```bash
python3 chat-simple/audit/ci_audit.py --base origin/master --title "my pr"
```

## Score & smoke-test a run locally

1. Run the deterministic live smoke gate against a built-in mock Ollama server:

   ```bash
   python3 chat-simple/audit/smoke.py \
     --src results/<run-dir> \
     --json /tmp/<run>-smoke.json \
     --screenshots /tmp/<run>-shots
   ```

2. Score the shipped source (optionally folding in the smoke gate):

   ```bash
   python3 chat-simple/audit/scorecard.py \
     --src results/<run-dir> \
     --prompt prompts/chat-simple/prompt.txt \
     --smoke /tmp/<run>-smoke.json \
     --json /tmp/<run>.json
   ```

Compare two runs category by category, or render the full quality + efficiency
leaderboard:

```bash
python3 chat-simple/audit/scorecard.py --compare \
  chat-simple/audit/results/yaah-dsf-02.json \
  chat-simple/audit/results/agy-neon-high.json

python3 chat-simple/audit/scorecard.py \
  --leaderboard chat-simple/audit/results/*.json \
  --efficiency chat-simple/audit/efficiency.json
```

## Current standing

| run | entrant | score | arch (auth) | verified | live smoke |
|---|---|---:|---:|---:|---|
| `yaah-dsf-02` | deepseek-v4.1-flash | **89.4** | 6.0/12 | 10.0/10 | ✅ 0 err (78/78 tests) |
| `agy-neon-high` | gemini-4-neon-high | **87.0** | 9.0/12 | 0.0/10 | ✅ 0 err |
| `yaas-0001` | deepseek-v4.1-flash | **78.6** | 3.0/12 | 0.0/10 | ✅ 0 err |
| `yaah-beam-free-02` | beam-contributor | **58.9** | 3.0/12 | 0.0/10 | ✅ 0 err (no reload) |
| `yaah-beam-free-01` | beam-contributor | **45.3** | 3.0/12 | 0.0/10 | ✅ 0 err (no reload) |
| `agy-hydrogen-low-01` | gemini-4-hydrogen-low | **40.0** *(74.3 raw)* | 3.0/12 | 10.0/10 | ❌ gate failed (`X-Ollama-Url` bug) |

See [`FINDINGS.md`](FINDINGS.md) for per-run analysis and the separate token /
wall-time / autonomy scorecard.

## Running the audit test suite

```bash
python3 -m unittest discover -s chat-simple/audit -v
```
