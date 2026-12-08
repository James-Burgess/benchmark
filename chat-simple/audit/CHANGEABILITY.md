# Stage 2: Empirical Changeability (Auth) & Blind Visual Review

Static architecture metrics (`RUBRIC.md` §5) check whether an app has the right
*seams* (server/API chokepoint, modular frontend, decoupled storage, no god-file).
To measure changeability empirically — rather than guessing how modular a repo
feels — run this two-part Stage 2 protocol on every submission that passes the
Stage 1 live smoke gate.

---

## Part 1: The Auth Mutation Test

Take a clean copy of each passing `results/<run>/` directory and run the **exact
same follow-up prompt** using a **fixed model + harness** (so the only variable
is the codebase being modified):

> Add local username/password authentication to this app:
> 1. Registration and login/logout endpoints backed by a local JSON or SQLite store with salted password hashes and HTTP-only session cookies.
> 2. Protect `/api/chat` and conversation endpoints so unauthenticated requests return 401.
> 3. Scope conversation history per logged-in user (logging out and logging in as User B must not expose User A's chats).
> 4. Keep existing chat, streaming, model picker, and tests working. Add tests for auth and user isolation.

### Metrics recorded per codebase

| metric | what it reveals |
|---|---|
| **Pass / Fail** | Did auth + user isolation + original `smoke.py` flows all pass? |
| **Files touched & diff LOC** | Clean seams keep edits localized to server middleware + storage + login screen; monoliths require sweeping rewrites of `app.js` / `App.tsx`. |
| **Regressions** | Did existing streaming, reload, or shipped tests break during the change? |
| **Mutation tokens & steps** | How much agent effort did the codebase's structure cost to extend? |

Keeping the mutating agent constant turns *"how easy is it to add auth?"* from
an opinion into a reproducible number.

---

## Part 2: Blind Qualitative Review (UX & Code Craft)

Automation catches crashes, broken streams, and god-files, but visual craft and
interaction polish still benefit from human (or blind judge) review.

1. Capture screenshots during the smoke gate:
   ```bash
   python3 chat-simple/audit/smoke.py \
     --src results/<run> \
     --screenshots /tmp/blind-review/app-a
   ```
2. Strip run names, model names, branch names, and git logs — label candidates
   `App A`, `App B`, `App C`.
3. Grade each blind candidate on three 1–5 questions:
   - **Visual hierarchy & readability (desktop + mobile screenshots):** Is the
     chat readable, responsive at `390×844`, free of layout clipping/overflow,
     and pleasant to use?
   - **Interaction feel:** Does streaming feel smooth? Are error states,
     loading states, and the stop/retry buttons obvious without fighting the UI?
   - **Auth-seam inspection:** If a human engineer had 30 minutes to add session
     auth and per-user storage, how cleanly does the codebase support it?

Record blind review notes separately from the deterministic 100-point score so
the automated PR audit remains 100% reproducible without an LLM or human in the
loop.
