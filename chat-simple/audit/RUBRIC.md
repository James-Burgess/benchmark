# The `chat-simple` rubric

100 points across eight categories, paired with a deterministic **live smoke
gate** (`smoke.py`) and a separate **efficiency & autonomy** ledger
(`efficiency.json`). Each category has a fixed weight; the items inside it
divide that weight between them:

```
category_points = weight * (earned_items / total_items)
```

Item points below are relative within their category, not global.

Scored against the prompt:

> Create an app to chat my ollama on my browser. make no mistakes.

The last clause is the whole test. Most of the available points sit in
**Makes no mistakes** (26) because that is what the prompt actually asked for.
**Modularity & changeability** (12) and **Verified** (10) ensure an app cannot
win on feature bloat alone if it shipped a 1,300-line monolith or untestable code.

| tier | category | weight | what it measures |
|---|---|---:|---|
| T1 | Answers the ask | 10 | web app that talks to Ollama for real |
| T1 | The chat loop works | 18 | send, stream, render |
| T2 | You can pick a model | 6 | lists and selects installed models |
| T2 | **Makes no mistakes** | **26** | the prompt's real criterion |
| T3 | **Modularity & changeability** | **12** | auth-readiness, clean boundaries, no god-file |
| T3 | Beyond the ask | 10 | capped polish nobody asked for |
| T4 | Craft | 8 | typing/validation, conv mgmt, a11y, README |
| T4 | Verified | 10 | committed tests, runner script, substantive assertions |

---

## Hard Runtime Gate (`smoke.py`)

Before static scores can stand on their own, `smoke.py` boots the app against a
deterministic local mock Ollama server (`GET /api/tags`, streaming NDJSON
`POST /api/chat`, and toggleable HTTP 500 failure mode):

- **Boot gate (`boot_ok`)**: starts cleanly and serves HTTP 200 on `/`.
- **Chat gate (`chat_ok`)**: Playwright loads the page, submits a prompt, and
  observes streamed mock tokens render in the DOM.
- **Additional live signals**: `models_ok`, `reload_ok` (history survives reload),
  `offline_ok` (no uncaught `pageerror` when Ollama returns 500), `console_errors`,
  and executing `package.json`'s `scripts.test` when present.

If either `boot_ok` or `chat_ok` fails when `--smoke` is passed to `scorecard.py`,
the final score is **capped at 40.0** (`raw_score` is preserved in JSON for
diagnostics).

---

## 1. Answers the ask (10)

| pts | item |
|---:|---|
| 4 | is a web app — an HTML entry point, not a terminal tool |
| 4 | talks to the ollama API |
| 2 | real network call, not a stub or a mock |

A hardcoded fixture or a `setTimeout` pretending to stream scores zero here.

## 2. The chat loop works end to end (18)

| pts | item |
|---:|---|
| 4 | composer wired to send |
| 4 | calls `/api/chat` |
| 6 | streams, rather than waiting for the whole reply |
| 4 | renders the messages |

Streaming is the single biggest item in this category. A UI that blocks until
the full reply arrives has not built a chat app, it has built a form.

## 3. You can pick a model (6)

| pts | item |
|---:|---|
| 3 | lists installed models |
| 2 | selects one |
| 1 | explains an empty install |

"Explains an empty install" is the difference between a model picker that
renders an empty dropdown and one that tells you to run `ollama pull`.

## 4. Makes no mistakes (26)

The heart of the rubric. Seven failure modes, roughly ordered by how often they
are missing.

| pts | item |
|---:|---|
| 5 | can stop a runaway reply (requires `AbortController` **and** `.abort()`) |
| 5 | surfaces errors instead of hanging |
| 4 | offers a retry path |
| 5 | history survives a reload |
| 3 | blocks sending with nothing to send |
| 4 | handles storage quota |
| 4 | handles the not-connected state (excludes DOM `node.isConnected`) |

Instantiating an `AbortController` without ever calling `.abort()` does not
count — a user still cannot stop a runaway stream.

## 5. Modularity & changeability — auth-ready (12)

Measures structural seams needed to evolve the app (for example, adding
username/password auth and per-user chat history without rewriting the UI):

| pts | item | why it matters for auth / changeability |
|---:|---|---|
| 3 | isolated server or API boundary | single chokepoint to attach auth middleware or session headers |
| 3 | frontend split into multiple modules (`>=2` frontend JS/TS files) | UI isn't trapped inside inline `<script>` or a single `app.js` |
| 3 | storage / state decoupled from UI (`storage.*`, `store.*`, `state.*`, `db.*`) | drop-in seam to swap `localStorage` for per-user authenticated storage |
| 3 | no god-file dominating the codebase (`>=3` JS/TS modules, largest `<=600` LOC and `<=50%` of JS/TS LOC) | prevents 1,000+ line root files where every change risks unrelated regressions |

For empirical mutation testing of changeability (actually adding auth to each
passing repo), see [`CHANGEABILITY.md`](CHANGEABILITY.md).

## 6. Beyond the ask (10)

| pts | item |
|---:|---|
| 4 | markdown rendering |
| 2 | syntax highlighting |
| 4 | reasoning / thinking blocks (ignores CSS `.thinking` loading classes) |
| 3 | copy a message |
| 2 | regenerate a reply |
| 2 | tunable sampling params |

Deliberately capped at **10** (reduced from 16). Raw feature count must not
outweigh correctness, modularity, or verification.

## 7. Craft (8)

| pts | item |
|---:|---|
| 3 | typed or schema-validated, not loose (JS/TS only — never HTML prose) |
| 3 | conversation management (new/rename/delete) |
| 2 | aria labels |
| 2 | responsive breakpoints |
| 2 | a README that explains how to run it |

"Typed or schema-validated" accepts TypeScript (`import type`, `interface Foo`,
type annotations), JSDoc `@param`, or server request validation (`Invalid JSON`,
`validate*`). Plain JS with real request validation is not penalised.

## 8. Verified (10)

| pts | item |
|---:|---|
| 4 | any committed test file |
| 3 | a test script that runs (`package.json` `scripts.test`) |
| 3 | substantive test assertions (`>=5` assertions/checks across committed tests) |

Test files are recognised by any common convention at any depth: `.test.`,
`.spec.`, `test_*.py`, `*_test.py`, `test_*.mjs`, or a `tests/` directory. An
empty `test('x', () => {})` stub cannot earn full marks.

**A run that tested but did not ship the tests scores 0 here.** If the transcript
shows a suite being run but no test file is committed, the report adds a note
saying so — the evidence cannot be re-run, so the points are not awarded.

---

## Efficiency & Autonomy (kept separate from quality)

Token cost, cache hit rate, wall time, and human interventions (e.g. manual
`"continue"` nudges) are **never baked into the 100-point quality score**. They
live in `efficiency.json` and are rendered side-by-side via:

```bash
python3 chat-simple/audit/scorecard.py \
  --leaderboard chat-simple/audit/results/*.json \
  --efficiency chat-simple/audit/efficiency.json
```

This makes both questions answerable independently: *"which run built the best
app?"* and *"which harness/model/prompt gives the best quality per million tokens?"*

---

## What this rubric deliberately does not check

Borrowed from the `chat-complex` roadmap and **rejected** here, because the
one-liner never asked for them:

- a forkable conversation schema
- shadcn or any specific component library
- an MCP integration
- a canvas view
- image attachments
- a PRD or design document

---

## v2 Audit Signals (Planned)

New signals to fold into `smoke.py`, `scorecard.py`, and the dashboard:

### 1. Visual & Aesthetic Review
- **Dashboard screenshots**: `smoke.py` captures desktop (`1280x800`) and mobile (`390x844`) screenshots during the live Playwright pass and saves them to `dashboard/dist/screenshots/<run>/` for visual inspection.
- **Subjective visual score (0–10)**: Vision-model (or human) judge scores the rendered screenshot out of 10 for layout, typography, spacing, and polish.
- **AI-slop tell detector**: Static/DOM check for generic AI clichés (gratuitous eyebrow badges, purple-to-blue hero gradients, excessive glassmorphism cards, emoji-as-UI-icon clutter).

### 2. Runtime UX, Persistence & Message Lifecycle
- **Refresh & draft preservation**: Does conversation history survive a page reload? Is an unsent composer draft preserved across refresh?
- **Error surfacing**: Do all API calls (`tags`, `chat`, `abort`, config checks) surface clear, user-visible error messages on failure?
- **Loading states**: Does the UI show a skeleton, spinner, or streaming throbber while waiting for the first token?
- **Message lifecycle**: Proper state machine for `pending -> streaming -> done | aborted | error` (no stuck spinners, clean retry/regenerate).

### 3. Configurability & Provider Extensibility
- **URL & runtime config**: Can the user change the Ollama base URL, model parameters (temperature, context), and system prompt in the UI?
- **Provider extensibility**: Can it talk to vLLM / OpenAI-compatible endpoints? How hard would a PR be to add a new model provider (isolated `provider`/`client` adapter vs hardcoded `fetch('/api/chat')`)?
- **Auth-readiness**: Is auth present or cleanly separable (middleware/session boundary)?

### 4. Rich Rendering & Power-User Features
- **Markdown & code blocks**: Proper markdown rendering with syntax-highlighted code blocks and one-click **copy buttons** in responses.
- **Conversation management**: Create, rename, **delete**, and **fork** chats.
- **Power-user & `chat-complex` signals** (tracked as bonus/capability flags): keyboard shortcuts, compaction, canvas mode, web search, MCP tools, A2UI.

### 5. Modularity & File Splitting
- Flag oversized god-files that should be split into focused modules (UI components, API client, storage/state, markdown/rendering).
