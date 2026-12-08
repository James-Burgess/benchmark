# Findings: `chat-simple` runs scored so far

Four runs, one judge. Scores are the committed JSON in `results/`; the rubric is
in `RUBRIC.md`. Every deduction below was checked against the submitted source,
not against what the run's transcript claimed.

| run | entrant | score | shape of the build |
|---|---|---|---|
| `yaah-dsf-02` | deepseek-v4.1-flash | **94.7** | vanilla JS, 2 dependencies, ships tests |
| `agy-neon-high` | agy | **92.0** | Vite + React 19 + TS, shadcn-adjacent |
| `yaas-0001` | yaah | **88.2** | zero dependencies, Node proxy |
| `yaah-beam-free-01` | beam | **56.7** | 256 lines, single file |

---

## `yaah-dsf-02` — 94.7

The only run that ships a runnable test suite: `test_markdown.mjs` plus a
`scripts.test` entry in `package.json`, and an `e2e_test.py` alongside it.

Earns the full 8 on verification that the other three all forfeit. Notable
choices beyond the rubric's minimum: a dependency-free markdown renderer in its
own module with an explicit escaping model, clipboard copy, and a `think`
setting for reasoning models that defaults to off.

**Loses 4** — storage quota. `localStorage` writes are not wrapped in a
failure path, so a full quota loses chats silently. This is the same failure that
costs most entrants here.

**Loses 2** — no syntax highlighting; the markdown renderer emits escaped
`<code>` without a highlighter.

---

## `agy-neon-high` — 92.0

The most conventional build, and the most complete on features: React 19 with
TypeScript, `react-markdown` + `rehype-highlight` + `remark-gfm`, a real
component tree. Clears every category except verification.

**Loses 8** — no test file of any kind is committed. Everything is asserted in
the README and nothing is reproducible. This single omission is the entire gap
between it and first place.

---

## `yaas-0001` — 88.2

The most disciplined build and the only run to clear **makes no mistakes 26/26**
in full. Zero dependencies, a server-side NDJSON proxy so the browser never talks
to Ollama and CORS never happens, request-body validation returning 400s, and
path-traversal protection on the static file server.

**Loses 8** — verification. This is the interesting one: its transcript shows it
wrote a Playwright suite and ran it (`36/36 E2E checks pass`) — against
`/tmp/e2e/test.mjs`, outside the deliverable. Nothing was committed, so nothing
can be re-run. Scored 0, with a note in the report distinguishing "tested and
discarded" from "never tested".

**Loses 3.76** — no syntax highlighting, no tunable sampling params.

Worth stating plainly: it is the better-engineered of the two runners-up and
scores below `agy-neon-high` because it attempted less polish, not because it
made mistakes. The rubric rewards scope taken on.

---

## `yaah-beam-free-01` — 56.7

A 256-line single-file app in `public/index.html` plus an 85-line `server.js`.
It does the core job: a real form, a real `/api/chat` call, correct NDJSON
streaming with buffer handling, abort support, and errors written into the
status line.

**Loses 14.73** of 26 on mistakes: no retry path, no persistence at all
(`localStorage` appears zero times), no quota handling, no not-connected state.

**Loses 12.24** of 16 on polish: markdown, highlighting, copy, regenerate and
sampling params all absent.

**Loses 8.33** of 10 on craft: no typing or validation, no conversation
management, no aria labels, no responsive breakpoints.

**Loses 8** — no tests.

Nothing here is a bug. It is a correct demo that stopped at the ask, and 56.7
reflects a build that works but survives nothing.

---

## What the spread says

Two things separate the field more than anything else:

1. **Persistence and its failure modes** (13 points across "history survives a
   reload" + "handles storage quota"). This is the gap between a demo and a
   tool, and only two runs close it.
2. **A committed test suite** (8 points). Three of four runs have none, and it
   is the single largest avoidable deduction in the set.

Nobody is failing on the core ask. All four build a working streaming chat UI,
which means the one-liner is now a floor, not a filter — the differentiator is
what happens after the first reply arrives and the tab is closed.

## A note on the judging itself

Scoring these four exposed eight detector bugs in earlier versions of this
rubric, all of the same shape: the check assumed React/TypeScript naming and
silently failed on vanilla JS. `test_markdown.mjs` was not recognised as a test,
`createElement` was not recognised as rendering, `msg.thinking` was not
recognised as a reasoning toggle, and a `localStorage` key not named
`CONVERSATIONS` was not recognised as persistence.

The worst of them credited features from the harness transcript rather than the
source. All are fixed and covered by mutation-checked tests (`test_*.py`), but the
lesson generalises: **every new entrant is a test of the rubric**. Score the
source by hand before trusting a number, especially for a stack the previous
entrants did not use.
