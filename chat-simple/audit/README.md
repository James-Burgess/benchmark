# Auditing `chat-simple` submissions

Everything needed to score, smoke-test, and compare `chat-simple` runs — plus
committed scores, live smoke results, and efficiency records for every run so far.

```
audit/
  README.md              this file - how to run it, how to add a run
  RUBRIC.md              the 100 points across 8 categories + runtime gate
  CRITERIA.md            PR hygiene rules (B1-B6 blocking, A1-A6 advisory)
  CHANGEABILITY.md       Stage 2 auth-mutation test & blind visual review protocol
  FINDINGS.md            what each entrant built, where it lost points, and cost
  scorecard.py           static judge, static code metrics, smoke gate & leaderboard
  smoke.py               live mock-Ollama smoke harness (HTTP + Playwright + npm test)
  audit_rules.py         blocking hygiene rules (B1-B6) and advisory rules (A1-A6)
  main.py                cron automation: audits open PRs, optionally comments
  efficiency.json        separate token / cache / wall-time / autonomy ledger
  results/<run>.json     committed scores + metrics + live smoke evidence
  test_*.py              91 unit tests
```

## Score & smoke-test a run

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

`--src` is a checked-out result directory (`package.json`, `src/`, `public/`,
`server.js`, ...). `--prompt` tells the judge which benchmark the run is entered
for; the fixture's `chat-<name>` directory selects it.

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
| `yaah-beam-free-01` | beam-contributor | **45.3** | 3.0/12 | 0.0/10 | ✅ 0 err (no reload) |

See [`FINDINGS.md`](FINDINGS.md) for per-run analysis and the separate token /
wall-time / autonomy scorecard.

## Adding a run

1. Put the entrant's work under `results/<run-name>/` (no `node_modules`, no
   build output, no `.yaah/` — rules B4 & B5).
2. Commit a `results/<run-name>/README.md` stating the model/harness, prompt
   fixture, and how to run it.
3. Run `smoke.py` and `scorecard.py` and commit the score JSON to
   `chat-simple/audit/results/<run-name>.json`.
4. Add token/timing telemetry to `chat-simple/audit/efficiency.json` and a
   summary to `FINDINGS.md`.

## Running the audit test suite

```bash
python3 -m unittest discover -s chat-simple/audit -v
```

## The automation

`main.py` is the cron entrypoint. It reads its install config, lists open PRs,
runs `audit_rules` over each, scores any run directories it finds, and prints a
verdict per PR. With `post_comments: true` it also posts one comment per PR,
keyed to the head SHA in the KV store so a daily cron does not repeat itself.

It uses no LLM: the audit is deterministic, so running it often costs nothing.

## Core principles

**A run is scored on what it shipped, not on what its agent said.** Harness
transcripts (`agent.json`, `events.jsonl`, `.yaah/`) are excluded from the
scanned source set.

**A run that tested but did not ship the tests scores 0 on verification.** If
the transcript proves a suite ran outside the deliverable, the report notes it
without awarding points.

**Quality and cost stay separate.** Token count, wall time, and human nudges
live in `efficiency.json` so you can measure both raw quality and quality per
million tokens without distorting either axis.
