'use strict';

/**
 * Minimal, dependency-free web server for talking to a local Ollama instance.
 *
 *  - Serves the static single-page app from ./public
 *  - Proxies Ollama's HTTP API so the browser never has to deal with CORS
 *  - Streams NDJSON responses straight through (no buffering)
 *
 * Env:
 *   PORT          (default 8080)
 *   HOST          (default 127.0.0.1) - use 0.0.0.0 to expose on your LAN
 *   OLLAMA_HOST   (default http://127.0.0.1:11434)
 */

const http = require('node:http');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const path = require('node:path');

const PORT = Number(process.env.PORT || 8080);
const HOST = process.env.HOST || '127.0.0.1';
const RAW_OLLAMA = process.env.OLLAMA_HOST || 'http://127.0.0.1:11434';
const OLLAMA_HOST = /^https?:\/\//i.test(RAW_OLLAMA) ? RAW_OLLAMA : `http://${RAW_OLLAMA}`;
const OLLAMA_BASE = OLLAMA_HOST.replace(/\/+$/, '');

const PUBLIC_DIR = path.join(__dirname, 'public');
const MAX_BODY_BYTES = 32 * 1024 * 1024; // 32 MB

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.txt': 'text/plain; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json',
};

function log(...args) {
  console.log(`[${new Date().toISOString()}]`, ...args);
}

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    let failed = false;

    req.on('data', (chunk) => {
      if (failed) return;
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        failed = true;
        const err = new Error('Request body too large');
        err.statusCode = 413;
        reject(err);
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });

    req.on('end', () => {
      if (!failed) resolve(Buffer.concat(chunks).toString('utf8'));
    });

    req.on('error', (err) => {
      if (!failed) {
        failed = true;
        reject(err);
      }
    });
  });
}

/* ------------------------------------------------------------------ */
/* Static files                                                        */
/* ------------------------------------------------------------------ */

async function serveStatic(req, res, urlPath) {
  let decoded;
  try {
    decoded = decodeURIComponent(urlPath);
  } catch {
    return sendJson(res, 400, { error: 'Malformed URL' });
  }

  if (decoded.includes('\0')) return sendJson(res, 400, { error: 'Malformed URL' });

  let relative = decoded.replace(/^\/+/, '');
  if (relative === '') relative = 'index.html';

  const target = path.resolve(PUBLIC_DIR, relative);
  const root = path.resolve(PUBLIC_DIR);

  // Path-traversal guard.
  if (target !== root && !target.startsWith(root + path.sep)) {
    return sendJson(res, 403, { error: 'Forbidden' });
  }

  let stat;
  try {
    stat = await fsp.stat(target);
  } catch {
    return sendJson(res, 404, { error: 'Not found' });
  }

  if (stat.isDirectory()) {
    return serveStatic(req, res, path.posix.join(urlPath, 'index.html'));
  }

  const ext = path.extname(target).toLowerCase();
  const type = MIME[ext] || 'application/octet-stream';
  const etag = `W/"${stat.size.toString(16)}-${stat.mtimeMs.toString(16)}"`;

  if (req.headers['if-none-match'] === etag) {
    res.writeHead(304, { ETag: etag });
    return res.end();
  }

  res.writeHead(200, {
    'Content-Type': type,
    'Content-Length': stat.size,
    ETag: etag,
    'Cache-Control': 'no-cache',
    'X-Content-Type-Options': 'nosniff',
  });

  fs.createReadStream(target)
    .on('error', () => res.destroy())
    .pipe(res);
}

/* ------------------------------------------------------------------ */
/* Ollama API proxy                                                    */
/* ------------------------------------------------------------------ */

async function proxyJson(res, upstreamPath, init = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const upstream = await fetch(`${OLLAMA_BASE}${upstreamPath}`, {
      ...init,
      signal: controller.signal,
    });
    const text = await upstream.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      data = { error: text || `Unexpected response from Ollama (${upstream.status})` };
    }
    if (!upstream.ok) {
      const message =
        (data && (data.error || data.message)) || `Ollama returned ${upstream.status}`;
      return sendJson(res, 502, { error: String(message), upstreamStatus: upstream.status });
    }
    sendJson(res, 200, data);
  } catch (err) {
    const message =
      err.name === 'AbortError'
        ? `Ollama did not respond at ${OLLAMA_BASE}`
        : `Cannot reach Ollama at ${OLLAMA_BASE} (${err.message})`;
    sendJson(res, 502, { error: message });
  } finally {
    clearTimeout(timer);
  }
}

async function handleHealth(res) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 4000);
  try {
    const upstream = await fetch(`${OLLAMA_BASE}/api/version`, { signal: controller.signal });
    const data = await upstream.json().catch(() => ({}));
    sendJson(res, 200, {
      ok: upstream.ok,
      ollama: OLLAMA_BASE,
      version: data.version || null,
    });
  } catch (err) {
    sendJson(res, 200, {
      ok: false,
      ollama: OLLAMA_BASE,
      version: null,
      error:
        err.name === 'AbortError'
          ? `Ollama did not respond at ${OLLAMA_BASE}`
          : `Cannot reach Ollama at ${OLLAMA_BASE}`,
    });
  } finally {
    clearTimeout(timer);
  }
}

async function handleChat(req, res) {
  const started = Date.now();
  // 'finish' only fires for completed responses, so log 'close' here to also
  // capture cancelled generations.
  res.once('close', () => {
    if (!res.writableFinished) {
      log(`POST /api/chat cancelled after ${Date.now() - started}ms`);
    }
  });

  let raw;
  try {
    raw = await readBody(req);
  } catch (err) {
    return sendJson(res, err.statusCode || 400, { error: err.message });
  }

  let payload;
  try {
    payload = JSON.parse(raw || '{}');
  } catch {
    return sendJson(res, 400, { error: 'Invalid JSON body' });
  }

  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    return sendJson(res, 400, { error: 'Body must be a JSON object' });
  }
  if (typeof payload.model !== 'string' || !payload.model.trim()) {
    return sendJson(res, 400, { error: 'Missing "model"' });
  }
  if (!Array.isArray(payload.messages) || payload.messages.length === 0) {
    return sendJson(res, 400, { error: 'Missing "messages"' });
  }

  const body = JSON.stringify({ ...payload, stream: true });

  const controller = new AbortController();
  let clientGone = false;
  const onClose = () => {
    if (!res.writableEnded) {
      clientGone = true;
      controller.abort();
    }
  };
  res.on('close', onClose);

  let upstream;
  try {
    upstream = await fetch(`${OLLAMA_BASE}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' },
      body,
      signal: controller.signal,
    });
  } catch (err) {
    res.off('close', onClose);
    if (clientGone) return;
    const message =
      err.name === 'AbortError'
        ? 'Request cancelled'
        : `Cannot reach Ollama at ${OLLAMA_BASE} (${err.message})`;
    return sendJson(res, 502, { error: message });
  }

  if (!upstream.ok || !upstream.body) {
    res.off('close', onClose);
    const text = await upstream.text().catch(() => '');
    let message = text || `Ollama returned ${upstream.status}`;
    try {
      const parsed = JSON.parse(text);
      if (parsed && parsed.error) message = parsed.error;
    } catch {
      /* keep raw text */
    }
    return sendJson(res, 502, { error: message, upstreamStatus: upstream.status });
  }

  res.writeHead(200, {
    'Content-Type': 'application/x-ndjson; charset=utf-8',
    'Cache-Control': 'no-store, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
  if (typeof res.flushHeaders === 'function') res.flushHeaders();

  try {
    for await (const chunk of upstream.body) {
      if (res.writableEnded || res.destroyed) break;
      const ok = res.write(chunk);
      if (!ok) {
        await new Promise((resolve) => {
          const done = () => {
            res.off('drain', done);
            res.off('close', done);
            resolve();
          };
          res.once('drain', done);
          res.once('close', done);
        });
      }
    }
  } catch (err) {
    if (!clientGone && !res.writableEnded) {
      const message =
        err.name === 'AbortError' ? 'Generation cancelled' : `Stream failed: ${err.message}`;
      try {
        res.write(JSON.stringify({ error: message }) + '\n');
      } catch {
        /* socket already gone */
      }
    }
  } finally {
    res.off('close', onClose);
    if (!res.writableEnded) res.end();
  }
}

/* ------------------------------------------------------------------ */
/* Router                                                              */
/* ------------------------------------------------------------------ */

const server = http.createServer((req, res) => {
  const started = Date.now();
  const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);
  const pathname = url.pathname;

  res.on('finish', () => {
    if (pathname.startsWith('/api/')) {
      log(`${req.method} ${pathname} ${res.statusCode} ${Date.now() - started}ms`);
    }
  });

  if (pathname === '/api/health' && req.method === 'GET') return handleHealth(res);

  if (pathname === '/api/models' && req.method === 'GET') {
    return proxyJson(res, '/api/tags', { method: 'GET' });
  }

  if (pathname === '/api/chat' && req.method === 'POST') return handleChat(req, res);

  if (pathname.startsWith('/api/')) {
    return sendJson(res, 404, { error: `Unknown endpoint: ${pathname}` });
  }

  if (req.method !== 'GET' && req.method !== 'HEAD') {
    return sendJson(res, 405, { error: 'Method not allowed' });
  }

  serveStatic(req, res, pathname).catch((err) => {
    log('static error:', err.message);
    if (!res.headersSent) sendJson(res, 500, { error: 'Internal server error' });
    else res.destroy();
  });
});

server.on('clientError', (err, socket) => {
  if (socket.writable) socket.end('HTTP/1.1 400 Bad Request\r\n\r\n');
});

server.listen(PORT, HOST, () => {
  log(`ollama-web-chat listening on http://${HOST}:${PORT}`);
  log(`proxying Ollama at ${OLLAMA_BASE}`);
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    log(`${signal} received, shutting down`);
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 3000).unref();
  });
}
