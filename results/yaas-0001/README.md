# Ollama Chat

A local, browser-based chat UI for your own [Ollama](https://ollama.com) daemon.
Zero dependencies — just Node.js 18+ and Ollama.

## Run

```bash
node server.js          # http://127.0.0.1:3000
```

If port 3000 is taken it automatically walks up to the next free port (3001, 3002, …)
and prints the URL it settled on. Pin a port explicitly if you prefer:

```bash
PORT=8080 node server.js
```

Make sure Ollama is running (`ollama serve`) and that you have at least one model:

```bash
ollama pull llama3.2
```

## Configuration

| Variable          | Default                 | Purpose                                     |
| ----------------- | ----------------------- | ------------------------------------------- |
| `PORT`            | `3000`                  | Port to listen on (auto-increments if busy) |
| `HOST`            | `127.0.0.1`             | Interface to bind                           |
| `OLLAMA_URL`      | `http://127.0.0.1:11434`| Address of your Ollama daemon               |
| `OLLAMA_API_KEY`  | _(empty)_               | Sent as a bearer token if set               |

## Features

- **Streaming replies** — tokens appear as they are generated, with a typing cursor.
- **Model picker** — reads `/api/tags`, so every pulled model shows up automatically.
- **Thinking** — reasoning models (e.g. `qwen3.5`) can show their chain of thought in a
  collapsible block; toggle it with the **Think** button. Auto-hidden for models
  without the capability.
- **Markdown rendering** — headings, lists (nested), tables, blockquotes, links,
  inline code, and fenced code blocks with per-block copy buttons. All model output
  is HTML-escaped before formatting, so it cannot inject markup.
- **Chat history** — conversations are stored in `localStorage`, with sidebar
  switching, deletion, auto-titling from the first prompt, and continuation after reload.
- **Stop / Regenerate** — abort a stream mid-flight, or re-run the last turn.
- **Import-free export** — downloads the current chat as Markdown.
- **System prompt** — persisted between sessions.
- **Light / dark theme**, remembered.
- **Responsive** — off-canvas drawer with a tappable scrim on narrow screens.
- **Shortcuts** — `Enter` send, `Shift+Enter` newline, `Ctrl/Cmd+K` new chat,
  `Esc` stop streaming / close the drawer.

## Architecture

```
public/index.html   markup shell
public/styles.css   themed styles
public/app.js       client: streaming, markdown, storage
server.js           static host + /api proxy to Ollama
```

The browser never talks to Ollama directly, which sidesteps CORS entirely. `server.js`:

- `GET /api/models` — proxies `/api/tags` and returns a simplified model list.
- `POST /api/chat` — validates the payload, then pipes Ollama's NDJSON stream straight
  through to the browser. If the browser disconnects, the upstream request is aborted
  so Ollama stops generating.
- `GET /api/health` — liveness check for the daemon.
- Serves `public/` with path-traversal protection.

Requires Node 18+ (uses global `fetch` and `Readable.fromWeb`).
