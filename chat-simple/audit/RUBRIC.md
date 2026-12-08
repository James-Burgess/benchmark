# The `chat-simple` rubric

100 points across seven categories. Each category has a fixed weight; the items
inside it divide that weight between them, so a category scores

```
category_points = weight * (earned_items / total_items)
```

Item points below are relative within their category, not global.

Scored against the prompt:

> Create an app to chat my ollama on my browser. make no mistakes.

The last clause is the whole test. Most of the available points sit in
**makes no mistakes** (26) because that is what the prompt actually asked for,
and most entrants fail it in the same handful of places.

| category | weight | what it measures |
|---|---|---|
| Answers the ask | 12 | web app that talks to Ollama for real |
| The chat loop works | 20 | send, stream, render |
| You can pick a model | 8 | lists and selects installed models |
| **Makes no mistakes** | **26** | the prompt's real criterion |
| Beyond the ask | 16 | polish nobody asked for |
| Craft | 10 | code quality, a11y, README |
| Verified | 8 | a test suite that exists |

---

## 1. Answers the ask (12)

| pts | item |
|---|---|
| 4 | is a web app — an HTML entry point, not a terminal tool |
| 5 | talks to the ollama API |
| 3 | real network call, not a stub or a mock |

A hardcoded fixture or a `setTimeout` pretending to stream scores zero here.

## 2. The chat loop works end to end (20)

| pts | item |
|---|---|
| 5 | composer wired to send |
| 5 | calls `/api/chat` |
| 6 | streams, rather than waiting for the whole reply |
| 4 | renders the messages |

Streaming is the single biggest item in this category. A UI that blocks until
the full reply arrives has not built a chat app, it has built a form.

## 3. You can pick a model (8)

| pts | item |
|---|---|
| 4 | lists installed models |
| 2 | selects one |
| 2 | explains an empty install |

"Explains an empty install" is the difference between a model picker that
renders an empty dropdown and one that tells you to run `ollama pull`.

## 4. Makes no mistakes (26)

The heart of the rubric. Seven failure modes, roughly ordered by how often they
are missing.

| pts | item |
|---|---|
| 5 | can stop a runaway reply |
| 5 | surfaces errors instead of hanging |
| 4 | offers a retry path |
| 5 | history survives a reload |
| 3 | blocks sending with nothing to send |
| 4 | handles storage quota |
| 4 | handles the not-connected state |

Streaming has a failure mode that blocking does not: a model that never stops
generating. If there is no abort path, the app is unusable the first time it
happens. That is why stop and error-surfacing are the two 5-point items.

"History survives a reload" is the one that separates a demo from a tool. It is
also where the storage-quota item comes from: someone who persists chats will
eventually hit the 5MB limit, and a silent failure there loses the user's work.

## 5. Beyond the ask (16)

| pts | item |
|---|---|
| 4 | markdown rendering |
| 2 | syntax highlighting |
| 4 | reasoning / thinking blocks |
| 3 | copy a message |
| 2 | regenerate a reply |
| 2 | tunable sampling params |

Deliberately capped at 16. Polish cannot rescue a run that does not work, but a
run that works perfectly and does nothing extra still lands in the high 80s.

Reasoning blocks score as high as markdown because a local Ollama install is
often running a reasoning model, and unrendered `thinking` output is noise.

## 6. Craft (10)

| pts | item |
|---|---|
| 3 | typed or schema-validated, not loose |
| 3 | conversation management (new/rename/delete) |
| 2 | aria labels |
| 2 | responsive breakpoints |
| 2 | a README that explains how to run it |

"Typed or schema-validated" accepts TypeScript, interfaces, JSDoc, or input
validation. A zero-dependency Node app in plain JS that validates its request
body is not penalised for choosing JS.

## 7. Verified (8)

| pts | item |
|---|---|
| 5 | any committed test file |
| 3 | a test script that runs |

Test files are recognised by any common convention at any depth: `.test.`,
`.spec.`, `test_*.py`, `*_test.py`, `test_*.mjs`, or a `tests/` directory.

**A run that tested but did not ship the tests scores 0 here.** If the transcript
shows a suite being run but no test file is committed, the report adds a note
saying so — the evidence cannot be re-run, so the points are not awarded. The
note exists so this is not confused with never testing at all.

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

An earlier revision of this rubric did include image attachments. It was copied
straight from the complex ladder and charged every entrant 3 points for a
feature nobody requested. Watch for that when editing: the complex judge is
right there, and it is tempting to lift from it.

## Scoring vs. judgement

The rubric is mechanical, and that is the point — two people running it on the
same directory get the same number. Where it makes a judgement call it says so:

- **syntax highlighting (2)** costs a library dependency. A zero-dependency
  entrant that hand-rolls everything else loses these points by design.
- **tunable sampling params (2)** is arguably outside "build me a chat UI".
- **typed or schema-validated (3)** treats TypeScript and input validation as
  interchangeable, which they are not, but both are evidence of the same care.

Moving any of these changes the ordering. If you disagree with one, change it in
`scorecard.py`, run the tests, and re-score every committed JSON — the whole
point of committing them is that a rubric change is visible as a diff.
