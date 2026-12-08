# Loom (Ollama Browser Chat)

A local-first browser chat application for [Ollama](https://ollama.com) with real-time NDJSON streaming, reasoning/thinking blocks, vision image attachments, conversation history, parameter controls, and built-in model management.

## Quick start

```bash
npm install
npm run dev
```

Open `http://localhost:5173`. By default, requests proxy through `/api/ollama` to `http://127.0.0.1:11434`, so you do not need to configure CORS for local Ollama.

## Production build

```bash
npm run build
npm start
```

This serves the built app and the `/api/ollama` streaming proxy on `http://127.0.0.1:4173`.

## Custom Ollama host or Direct browser mode

- **Custom proxy target**: set `OLLAMA_HOST` before starting dev or production:
  ```bash
  OLLAMA_HOST=http://192.168.1.50:11434 npm run dev
  ```
- **Direct browser URL mode**: open the **Ollama & Models** panel in the app, switch from **Local proxy** to **Direct URL**, and enter your Ollama endpoint. If your browser blocks cross-origin requests, start Ollama with:
  ```bash
  OLLAMA_ORIGINS="*" ollama serve
  ```

## Features

- **Streaming chat** (`/api/chat`) with live token speed (`tok/s`), token counts, and instant stop (`Esc` or Stop button)
- **Reasoning blocks**: supports both native `message.thinking` streams and inline `<think>...</think>` tags
- **Vision attachments**: attach, paste, or drag-and-drop images for multimodal models
- **Model management**: discover installed models (`/api/tags`), see models loaded in memory (`/api/ps`), pull models with live progress (`/api/pull`), and delete models (`/api/delete`)
- **Per-chat controls**: system prompt presets, temperature, top_p, context window (`num_ctx`), max output tokens, repeat penalty, and thinking mode
- **Local persistence & export**: chats saved in `localStorage`, search/filter, rename, edit & resend, regenerate, and export to Markdown or JSON
