# Pull request audit rules

Two separate questions about a PR to this repo:

1. **Is the record trustworthy?** (`audit_rules.py`, this file) — blocking
   hygiene rules. A PR that fails these is not a benchmark record, whatever its
   app scores.
2. **Is the app good?** (`scorecard.py`, `RUBRIC.md`) — the 100-point score.

A PR needs both. Hygiene rules are in `audit_rules.py`; the score is in
`scorecard.py`. `main.py` runs them together on every open PR.

## What the repo is for

- `prompts/<name>/` holds the frozen fixtures (the prompt, plus a PRD and design
  doc for the complex task).
- `results/<run-name>/` holds the app one model/harness produced from a fixture.
- `README.md` indexes runs under "History of runs".

## Blocking rules (P1)

| id | rule | why it matters |
|----|------|----------------|
| B1 | Changes are confined to `results/**`, `chat-*/audit/**`, `.github/workflows/benchmark-audit.yml`, plus the run index in `README.md`. `prompts/**` is **not** allowed. | A PR that edits `prompts/` silently redefines the task, so old and new runs stop being comparable. The audit dir and workflow are exempt so the judge and CI can be maintained. |
| B2 | The result directory name is verifiable from committed evidence — a `log.txt` command line, or a `model:` / `harness:` line in the result README. | Mislabelled results get attributed to the wrong model in every later comparison. |
| B3 | The result records which prompt it answered, and that prompt matches a fixture in `prompts/`. | Without a pinned prompt the result cannot be reproduced or compared. |
| B4 | No harness metadata, credentials, or absolute host paths anywhere in the change — in path names or file contents (`.yaah/`, `/home/<user>/`, `/Users/<user>/`, API keys, tokens, private keys). | `agent.json` embeds the harness system prompt and 100+ absolute paths; committing it leaks local layout and bloats the record. |
| B5 | No `node_modules/`, build output (`dist/`, `build/`), or caches (`*.tsbuildinfo`) committed. | The record archives *what was written*, not regenerable blobs. These also make diffs unreviewable. |
| B6 | The PR does not revert or delete fixtures, prior results, or the run index. | A branch cut before the fixtures were committed deletes them on merge. |

## Advisory rules (P2)

| id | rule | why it matters |
|----|------|----------------|
| A1 | The app runs from the committed files (documented `npm run dev` / `npm start` / `node server.js` works; dependencies declared). | A record whose app cannot start cannot be scored. |
| A2 | A `README.md` inside the result states how to run it and what was verified. | Makes the record self-describing. |
| A3 | If the result claims verification (`verified`, `tested`, `typecheck`, `e2e`), it ships something re-runnable. | Self-reported "tests passed" is not a benchmark signal if nobody can re-check it. |
| A4 | No typo-duplicate filenames in one directory. | Signals an unreviewed dump. |
| A5 | Commit message and PR title identify the run (model + harness + fixture). | Keeps history navigable. |
| A6 | The run is listed in the `README.md` "History of runs" index. | The archive is only navigable if each run is registered. |

## Verdict

Each finding reports `pass` / `fail` / `n/a` with the evidence that produced it.

- **BLOCK** — any P1 fails.
- **REQUEST_CHANGES** — no P1 failures, ≥2 P2 failures.
- **APPROVE_WITH_NOTES** — no P1 failures, ≤1 P2 failure.
- **APPROVE** — everything passes.

## Relationship to the score

The two are independent on purpose. `yaah-beam-free-01` is a perfectly hygienic
record that scores 56.7; a hypothetical clean 100-point app committed with
`node_modules` would be blocked regardless. Hygiene protects the archive,
the score ranks the work.
