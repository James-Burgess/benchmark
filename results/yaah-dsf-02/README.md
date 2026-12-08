# Ollama Chat

A browser chat UI for a local [Ollama](https://ollama.com) server.

**Zero dependencies.** No `npm install`, no build step, no bundler — just Node
and a browser. Everything runs on your machine; no request ever leaves it.

```
npm start          # http://127.0.0.1:8080
```

## Requirements

- Ollama running locally (`ollama serve`) with at least one model pulled
  (`ollama pull qwen3.5:4b`)
- Node.js 18.17+ (uses the built-in `fetch`)

## Why there is a server

Ollama listens on `127.0.0.1:11434`. Pointing the page directly at it would
require CORS exceptions and would hard-code the host. `server.js` instead:

- proxies `/api/chat` and streams Ollama's NDJSON straight through, unbuffered
- proxies `/api/tags` as `/api/models` and adds `/api/health`
- aborts the upstream request when you stop a reply or close the tab
- serves the static app with path-traversal protection

The browser therefore only ever talks to one origin.

## Features

| | |
|---|---|
| **Streaming replies** | Tokens render as they arrive, with a live caret |
| **Reasoning view** | Models that emit `thinking` get a collapsible panel |
| **Markdown** | Headings, lists, tables, blockquotes, links, code blocks with copy buttons |
| **Images** | Attach, paste, or drag-and-drop images for vision models |
| **History** | Conversations persist in `localStorage`, grouped by date |
| **Controls** | Stop mid-generation, retry a reply, delete a message, clear a chat |
| **Settings** | System prompt, thinking mode, temperature, max tokens, context window, keep-alive |
| **Theming** | Dark/light, remembered between visits |
| **Responsive** | Off-canvas sidebar on mobile, full keyboard support |

### Keyboard shortcuts

| Key | Action |
|---|---|
| `Enter` | Send |
| `Shift` + `Enter` | New line |
| `/` | Focus the composer |
| `Ctrl`/`Cmd` + `K` | New chat |
| `Escape` | Stop generating, or close a dialog |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | Port to listen on |
| `HOST` | `127.0.0.1` | Set `0.0.0.0` to reach it from other devices |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama base URL (accepts `host:port` too) |

```bash
PORT=3000 OLLAMA_HOST=http://192.168.1.50:11434 npm start
```

> The server has no authentication. Binding to `0.0.0.0` exposes your models to
> anyone who can reach the port — keep it on localhost unless you trust the network.

## A note on `Thinking mode`

The default is **Answer only** (`think: false`).

Reasoning models stream hidden chain-of-thought that consumes the *same* token
budget as the visible answer. With a modest **Max tokens** setting, a reasoning
model can spend the entire budget thinking and return nothing at all. If you
prefer seeing the reasoning, switch to **Show reasoning** and raise **Max tokens**
accordingly. When a reply does come back empty, the UI explains which setting to
change instead of showing a blank bubble.

## Tests

```bash
npm test           # 78 unit tests for the Markdown renderer (incl. XSS payloads)
npm run test:e2e   # 144 browser checks (needs Playwright + a running server)
```

`test_markdown.mjs` needs nothing but Node. `e2e_test.py` drives real Chromium via
Python Playwright and expects the server on port 8080 plus a live Ollama.

Markdown rendering is verified by injecting conversations into `localStorage`
rather than depending on unpredictable model output; only a couple of checks use
live inference, so a slow CPU still finishes the suite.

## Files

```
server.js            static server + Ollama proxy + streaming relay
public/index.html    app shell, settings dialog, message template
public/styles.css    design tokens, dark/light themes, responsive layout
public/app.js        state, streaming, rendering, persistence, events
public/markdown.js   dependency-free Markdown renderer (escapes everything)
test_markdown.mjs    renderer unit tests
e2e_test.py          end-to-end browser tests
```

## Security notes

Model output is untrusted input, so `markdown.js` escapes the entire string
*before* introducing any tags, and every attribute value passes through a URL
allowlist. Raw HTML in a reply is displayed as text, never parsed. The renderer
test suite asserts that only allowlisted tags appear in the output and that no
`on*` handler or `javascript:` URL can be produced.
