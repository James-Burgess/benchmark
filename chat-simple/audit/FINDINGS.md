# Findings: `chat-simple` runs scored so far

Six runs, one judge (`scorecard.py`), and one live mock-Ollama smoke gate
(`smoke.py`). Scores are committed in `results/`; token efficiency and autonomy
live separately in `efficiency.json`. Every deduction below was verified against
shipped source and live execution, never against harness transcripts.

## Quality standing (100-point rubric)

| run | score | mistakes | arch (auth) | verified | largest JS/TS | live smoke |
|---|---:|---:|---:|---:|---|---|
| `yaah-dsf-02` | **89.4** | 22.53/26 | 6.0/12 | 10.0/10 | `public/app.js` (1335L, 65.6%) | ✅ 0 err (78/78 tests) |
| `agy-neon-high` | **87.0** | 26.0/26 | 9.0/12 | 0.0/10 | `src/App.tsx` (889L, 26.0%) | ✅ 0 err (no tests) |
| `yaas-0001` | **78.6** | 26.0/26 | 3.0/12 | 0.0/10 | `public/app.js` (1145L, 77.8%) | ✅ 0 err (no tests) |
| `yaah-beam-free-02` | **58.9** | 14.73/26 | 3.0/12 | 0.0/10 | `public/app.js` (462L, 78.8%) | ✅ 0 err (no reload) |
| `yaah-beam-free-01` | **45.3** | 6.93/26 | 3.0/12 | 0.0/10 | `server.js` (85L; inline HTML) | ✅ 0 err (no reload) |
| `agy-hydrogen-low-01` | **40.0** *(74.3 raw)* | 19.93/26 | 3.0/12 | 10.0/10 | `public/app.js` (602L, 79.4%) | ❌ gate failed (`X-Ollama-Url` bug; 3/3 tests) |

## Efficiency & autonomy (separate from quality)

| run | entrant | total tokens | cache hit | wall time | nudges | pts / 1M tok |
|---|---|---:|---:|---:|---:|---:|
| `yaah-dsf-02` | deepseek-v4.1-flash (`yaah`) | 5,240,950 | 84.6% | 39m25s | 0 | 17.1 |
| `agy-neon-high` | gemini-4-neon-high (`agy -p`) | 2,315,703 | 93.9% | 11m26s | 0 | 37.6 |
| `yaas-0001` | deepseek-v4.1-flash (`yaah` early) | — | — | 33m12s | 0 | — |
| `yaah-beam-free-02` | beam-contributor (`yaah` trailing-harpoon) | 4,605,239 | 92.5% | 16m19s | 2 | 12.8 |
| `yaah-beam-free-01` | beam-contributor (`yaah` generalist) | 487,828 | 86.9% | 5m47s | 2 | 92.9 |
| `agy-hydrogen-low-01` | gemini-4-hydrogen-low (`agy -p`) | — | — | 1m21s | 0 | — |

---

## `yaah-dsf-02` — 89.4

The strongest verified run: ships `test_markdown.mjs` (226 LOC; **78/78 passing**
during live smoke execution) plus `e2e_test.py` (600 LOC Playwright suite) and
`scripts.test` in `package.json`. Passes all live smoke checks including reload
persistence and offline resilience with 0 console errors.

- **Loses 6.0** on architecture (6/12): clean `server.js` (387L) and extracted
  `public/markdown.js` (312L), but `public/app.js` is a **1,335-line monolith**
  (65.6% of app JS).
- **Loses 3.47** on mistakes (22.53/26): no storage quota handling.
- **Loses 1.18** on polish (8.82/10): no syntax highlighter.

---

## `agy-neon-high` — 87.0

Cleanest architecture and most complete product: React 19 + TypeScript + Vite +
`server.mjs` proxy, dedicated `src/lib/ollama.ts` API client (461L), dedicated
`src/lib/storage.ts` (156L) with real quota fallback, and 6 separate UI
components. Passes every live smoke check with 0 console errors.

- **Loses 10.0** on verification (0/10): zero committed tests.
- **Loses 3.0** on architecture (9/12): best auth-readiness in the field,
  penalized only because `src/App.tsx` is 889 LOC (>600 LOC cap).
- **Efficiency note:** Best quality/cost balance (**2.32M tokens**, 93.9% cache
  hit, 11m26s, 0 nudges — `37.6 pts / 1M tokens`).

---

## `yaas-0001` — 78.6

Zero dependencies, clean Node proxy (`server.js`, 326L) with request validation
and path-traversal protection, and clears **Makes no mistakes 26/26** in full.
Passes all live smoke checks with 0 console errors.

- **Loses 10.0** on verification (0/10): ran 36 Playwright checks in `/tmp`
  without committing them.
- **Loses 9.0** on architecture (3/12): single 1,145-line `public/app.js`
  (77.8% of app JS).

---

## `yaah-beam-free-02` — 58.9

A clear `+13.6` quality jump over `yaah-beam-free-01`: zero-dep Node `server.js`
(124L) + separate `public/app.js` (462L), `public/style.css`, and
`public/index.html` with a real working Stop button (`AbortController` +
`.abort()`), markdown rendering, thinking blocks, image attachments, and
sampling params. Passes live `boot`, `models`, streaming `chat`, and `offline`
with 0 console errors.

- **Loses 11.27** on mistakes (14.73/26): `localStorage` only persists settings
  (`systemPrompt`, `temperature`), not conversation history (`reload_ok: false`),
  plus no retry path and no quota handling.
- **Loses 9.0** on architecture (3/12): single 462L `app.js` (78.8% of JS).
- **Loses 10.0** on verification (0/10): no committed tests.
- **Efficiency note:** Trailing Harpoon boosted cache hit to **92.5%** over 96
  steps, though early tool-call path corruption inflated total tokens to 4.61M.

---

## `yaah-beam-free-01` — 45.3

Compact 85-line Express `server.js` + 171-line single-file `public/index.html`.
Boots and streams cleanly (`0` console errors) at just **488k tokens**, but has
no persistence (`reload_ok: false`), no working Stop button (instantiates
`AbortController` with zero `.abort()` calls), no markdown, and no tests.

---

## `agy-hydrogen-low-01` — 40.0 *(capped from 74.3 raw)*

Built in **1m21s**: zero-dep Node proxy (`server.js`, 156L) + `public/app.js`
(602L) + `test.js` (113L; `npm test` passes 3/3, earning `verified 10/10`).

- **Failed the live runtime gate (`capped at 40.0`):** `server.js` reads
  `OLLAMA_HOST`, **but `public/app.js` sends `X-Ollama-Url: http://127.0.0.1:11434`
  on every request by default**, overriding the server's `OLLAMA_HOST` and
  returning `502 ECONNREFUSED 127.0.0.1:11434` against any non-default Ollama
  host/port.
- **Other deductions (raw 74.3):** `architecture 3/12` (602L single `app.js`),
  no `README.md`, no storage quota handling, no reasoning blocks.

---

## Detector audit notes (false positives fixed across revisions)

1. **Unused `AbortController`:** `yaah-beam-free-01` created `AbortController`
   with zero `.abort()` calls — now requires both.
2. **CSS `.thinking` class:** `yaah-beam-free-01`'s `.thinking { opacity: .6 }`
   matched reasoning blocks — CSS selectors are now ignored.
3. **DOM `node.isConnected`:** `yaah-dsf-02`'s toast cleanup matched Ollama
   connection state — bare DOM `.isConnected` is excluded.
4. **HTML `<meta>` prose `"interface for"`:** matched `interface \w+` for TS —
   typing/validation now scans JS/TS only.
5. **Settings-only `localStorage`:** `yaah-beam-free-02`'s `loadSettings()`
   used `STORAGE_KEY = 'ollama-chat:v1'` and matched chat persistence —
   `conv_load` now ignores `loadSettings`/`saveSettings` and checks a local
   window for plural chat/conversation/message persistence.
6. **Sidebar `#systemPrompt` textarea:** `smoke.py` previously picked the first
   visible `<textarea>` (hitting `#systemPrompt` on `yaah-beam-free-02`).
   `find_composer()` now prefers chat composer selectors over system prompts.
