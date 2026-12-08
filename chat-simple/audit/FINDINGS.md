# Findings: `chat-simple` runs scored so far

Four runs, one judge (`scorecard.py`), and one live mock-Ollama smoke gate
(`smoke.py`). Scores are committed in `results/`; token efficiency and autonomy
live separately in `efficiency.json`. Every deduction below was verified against
shipped source and live execution, never against harness transcripts.

## Quality standing (100-point rubric)

| run | score | mistakes | arch (auth) | verified | largest JS/TS | live smoke |
|---|---:|---:|---:|---:|---|---|
| `yaah-dsf-02` | **89.4** | 22.53/26 | 6.0/12 | 10.0/10 | `public/app.js` (1335L, 65.6%) | ✅ 0 err (78/78 tests) |
| `agy-neon-high` | **87.0** | 26.0/26 | 9.0/12 | 0.0/10 | `src/App.tsx` (889L, 26.0%) | ✅ 0 err (no tests) |
| `yaas-0001` | **78.6** | 26.0/26 | 3.0/12 | 0.0/10 | `public/app.js` (1145L, 77.8%) | ✅ 0 err (no tests) |
| `yaah-beam-free-01` | **45.3** | 6.93/26 | 3.0/12 | 0.0/10 | `server.js` (85L; inline HTML) | ✅ 0 err (no reload) |

## Efficiency & autonomy (separate from quality)

| run | entrant | total tokens | cache hit | wall time | nudges | pts / 1M tok |
|---|---|---:|---:|---:|---:|---:|
| `yaah-dsf-02` | deepseek-v4.1-flash (`yaah`) | 5,240,950 | 84.6% | 39m25s | 0 | 17.1 |
| `agy-neon-high` | gemini-4-neon-high (`agy -p`) | 2,315,703 | 93.9% | 11m26s | 0 | 37.6 |
| `yaas-0001` | deepseek-v4.1-flash (`yaah` early) | — | — | 33m12s | 0 | — |
| `yaah-beam-free-01` | beam-contributor (`yaah`) | 487,828 | 86.9% | 5m47s | 2 | 92.9 |

---

## `yaah-dsf-02` — 89.4

The only run that ships a runnable, substantive test suite: `test_markdown.mjs`
(226 LOC; **78/78 passing** during live smoke execution) plus `e2e_test.py`
(600 LOC Playwright suite) and `scripts.test` in `package.json`. Passes all live
smoke checks including reload persistence and offline resilience with 0 console
errors.

- **Loses 6.0** on architecture (6/12): clean `server.js` (387L) and extracted
  `public/markdown.js` (312L), but `public/app.js` is a **1,335-line monolith**
  (65.6% of app JS) interleaving storage, state, streaming, and DOM rendering.
  Adding per-user auth storage would require untangling `app.js`.
- **Loses 3.47** on mistakes (22.53/26): `localStorage` writes have no storage
  quota handling.
- **Loses 1.18** on polish (8.82/10): no syntax highlighter.
- **Efficiency note:** Highest token burn by far (**5.24M tokens**, 80 steps,
  39m25s) — `17.1 pts / 1M tokens`.

---

## `agy-neon-high` — 87.0

The cleanest architecture and most complete product: React 19 + TypeScript +
Vite + `server.mjs` proxy, dedicated `src/lib/ollama.ts` API client (461L),
dedicated `src/lib/storage.ts` (156L) with real quota fallback (strips inline
images from older chats on quota error), and 6 separate UI components. Passes
every live smoke check (`boot`, `models`, `chat`, `reload`, `offline`) with 0
console errors.

- **Loses 10.0** on verification (0/10): zero committed tests. This single
  omission is more than 4× the 2.4-point gap to first place.
- **Loses 3.0** on architecture (9/12): best auth-readiness in the field
  (obvious middleware seam in `server.mjs` + `src/lib/ollama.ts`, drop-in
  persistence seam in `src/lib/storage.ts`), penalized only because `src/App.tsx`
  is still 889 LOC (>600 LOC god-file cap).
- **Efficiency note:** Best balance of quality and cost so far (**2.32M tokens**,
  93.9% cache hit, 11m26s, 0 nudges — `37.6 pts / 1M tokens`).

---

## `yaas-0001` — 78.6

Zero dependencies, clean Node proxy (`server.js`, 326L) with request validation
and path-traversal protection, and clears **Makes no mistakes 26/26** in full
(including real storage-quota toast handling). Passes all live smoke checks
(`boot`, `models`, `chat`, `reload`, `offline`) with 0 console errors.

- **Loses 10.0** on verification (0/10): transcript shows it wrote and ran 36
  Playwright checks in `/tmp/e2e/test.mjs`, but committed none of them.
- **Loses 9.0** on architecture (3/12): everything on the frontend lives in a
  single **1,145-line `public/app.js`** (77.8% of app JS).
- **Loses 2.35** on polish (7.65/10): no syntax highlighting, no sampling params.

---

## `yaah-beam-free-01` — 45.3

A compact 85-line Express `server.js` plus a single 171-line `public/index.html`
with inline CSS and JS. Boots cleanly, lists models, streams replies, and handles
offline 500s without crashing (`0` console errors) — at **488k tokens** ($0 on
OpenCode Go), though it needed **2 manual `"continue"` nudges**.

- **Loses 19.07** on mistakes (6.93/26): no retry, no persistence (confirmed
  `reload_ok: false` by live smoke), no quota handling, no offline banner, and
  **no working stop button** (`abortCtrl = new AbortController()` is created
  with zero `.abort()` calls anywhere in the file).
- **Loses 10.0** on polish (0/10): no markdown, copy, regenerate, sampling
  params, or reasoning display (it sends a `think` checkbox but never renders
  `thinking` tokens; `.thinking` in CSS is only a loading placeholder).
- **Loses 9.0** on architecture (3/12): inline HTML+CSS+JS monolith.
- **Loses 10.0** on verification (0/10): no tests.

---

## What the spread says

Three dimensions now cleanly separate the field:

1. **Modularity & auth-readiness (12 pts):** `agy-neon-high` (9/12) vs
   `yaah-dsf-02` (6/12) vs `yaas-0001` & `beam` (3/12). Vanilla JS runs tended
   to grow 1,100–1,300 line `app.js` monoliths; even the React run let `App.tsx`
   hit 889 lines.
2. **Committed, substantive tests (10 pts):** Only `yaah-dsf-02` shipped tests
   and proved them runnable (`78/78` live pass).
3. **Efficiency vs. quality:** `yaah-dsf-02` beat `agy-neon-high` by 2.4 quality
   points while spending **2.26× the tokens** and **3.4× the wall time** —
   highlighting why efficiency is tracked alongside quality rather than hidden.

## Detector audit notes (false positives fixed in this revision)

Auditing the first rubric against the real source caught four false positives,
now fixed and locked down with regression tests in `test_scorecard.py`:

1. **Unused `AbortController`:** `yaah-beam-free-01` instantiated
   `AbortController` without ever calling `.abort()`. Now requires both.
2. **CSS `.thinking` class:** `yaah-beam-free-01`'s `.thinking { opacity: .6 }`
   loading style matched reasoning blocks. CSS selector lines are now ignored.
3. **DOM `node.isConnected`:** `yaah-dsf-02`'s toast cleanup
   (`if (!node.isConnected) return;`) matched Ollama connection state. Bare DOM
   `.isConnected` is now excluded.
4. **HTML `<meta>` prose `"interface for"`:** `yaah-dsf-02`'s `<meta>` tag
   matched `interface \w+` (case-insensitive) for TypeScript typing. Typing and
   validation checks now scan JS/TS files only with case-sensitive TS patterns.
