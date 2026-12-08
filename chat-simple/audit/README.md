# Auditing `chat-simple` submissions

Everything needed to score a `chat-simple` run, plus the scores of every run
scored so far and the reasoning behind them.

```
audit/
  README.md              this file - how to run it, how to add a run
  RUBRIC.md              the 100 points, category by category
  FINDINGS.md            what each entrant did, and what it cost them
  scorecard.py           the judge
  audit_rules.py         blocking hygiene rules (B1-B9)
  main.py                cron automation: audits open PRs, optionally comments
  results/<run>.json     committed scores - the comparison record
  test_*.py              66 tests
```

## Score a run

```bash
python3 chat-simple/audit/scorecard.py \
  --src results/<run-dir> \
  --prompt prompts/chat-simple/prompt.txt
```

`--src` is a checked-out result directory (one that contains `package.json`,
`src/`, `public/`, `server.js`, ...). `--prompt` tells the judge which benchmark
the run is entered for; the fixture's `chat-<name>` directory selects it.

Add `--json out.json` to write a machine-readable score, or
`--compare a.json b.json` to diff two runs category by category.

Run it against every committed score to see the current standing:

```bash
python3 chat-simple/audit/scorecard.py --compare \
  chat-simple/audit/results/yaah-dsf-02.json \
  chat-simple/audit/results/yaah-beam-free-01.json
```

## Current standing

| run | entrant | score |
|---|---|---|
| `yaah-dsf-02` | deepseek-v4.1-flash | **94.7** |
| `agy-neon-high` | agy | **92.0** |
| `yaas-0001` | yaah | **88.2** |
| `yaah-beam-free-01` | beam | **56.7** |

See `FINDINGS.md` for what each one lost points for, and why.

## Adding a run

1. Put the entrant's work under `results/<run-name>/` (this is the deliverable,
   so no `node_modules`, no build output - rule B5).
2. Commit a `results/<run-name>/README.md` saying how to run it.
3. Score it:
   ```bash
   python3 chat-simple/audit/scorecard.py --src results/<run-name> \
     --prompt prompts/chat-simple/prompt.txt --json /tmp/<run>.json
   ```
4. Copy the JSON to `chat-simple/audit/results/<run-name>.json` and add a row to
   `FINDINGS.md`.

Scores are committed on purpose. A score with no evidence behind it is an
opinion; the JSON carries the file and line each point was earned from, so a
later entrant can be compared against the same record.

## The automation

`main.py` is the cron entrypoint. It reads its install config, lists open PRs,
runs `audit_rules` over each, scores any run directories it finds, and prints a
verdict per PR. With `post_comments: true` it also posts one comment per PR,
keyed to the head SHA in the KV store so a daily cron does not repeat itself.

It uses no LLM: the audit is deterministic, so running it often costs nothing.

## Two rules that matter more than the rest

**A run is scored on what it shipped, not on what its agent said.** Harness
transcripts (`agent.json`, `events.jsonl`, `.yaah/`) are excluded from the
scanned source set. Otherwise a transcript that merely *describes* a feature
earns points for it. There is a mutation-checked test for this.

**A run that tested but did not ship the tests scores 0 on verification.** One
entrant wrote a 36-check suite to `/tmp`, ran it, reported `36/36 E2E checks
pass`, and committed none of it. That is not the same failure as not testing at
all, so the report says which one happened - but the points are not awarded,
because nobody can re-run the evidence.
