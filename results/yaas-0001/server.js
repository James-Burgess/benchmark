/**
 * Ollama Chat — zero-dependency web server.
 *
 * Serves the static UI from ./public and proxies to a local Ollama daemon so the
 * browser never has to deal with CORS. Streaming responses are piped straight
 * through (NDJSON), so tokens appear as they are generated.
 *
 *   PORT=3000 OLLAMA_URL=http://127.0.0.1:11434 node server.js
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.join(__dirname, 'public');

const PORT = Number.parseInt(process.env.PORT ?? '3000', 10);
const HOST = process.env.HOST ?? '127.0.0.1';
const AUTO_PORT = process.env.PORT === undefined; // explicit PORT = do not shuffle
const OLLAMA_URL = (process.env.OLLAMA_URL ?? 'http://127.0.0.1:11434').replace(/\/+$/, '');
const OLLAMA_API_KEY = process.env.OLLAMA_API_KEY ?? '';
const MAX_BODY_BYTES = 32 * 1024 * 1024;

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.txt': 'text/plain; charset=utf-8',
  '.map': 'application/json; charset=utf-8'
};

/* ------------------------------------------------------------------ helpers */

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': Buffer.byteLength(body),
    'cache-control': 'no-store'
  });
  res.end(body);
}

function readBody(req, limit = MAX_BODY_BYTES) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > limit) {
        reject(Object.assign(new Error('Request body too large'), { statusCode: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

function ollamaHeaders(extra = {}) {
  const headers = { ...extra };
  if (OLLAMA_API_KEY) headers.authorization = `Bearer ${OLLAMA_API_KEY}`;
  return headers;
}

/** Forward a simple (non-streaming) request to Ollama and relay the result. */
async function proxyJson(res, endpoint, init = {}) {
  const upstream = await fetch(`${OLLAMA_URL}${endpoint}`, {
    ...init,
    headers: ollamaHeaders(init.headers ?? {})
  });
  const text = await upstream.text();
  res.writeHead(upstream.status, {
    'content-type': upstream.headers.get('content-type') ?? 'application/json; charset=utf-8',
    'cache-control': 'no-store'
  });
  res.end(text);
}

/* -------------------------------------------------------------------- routes */

async function handleModels(res) {
  const upstream = await fetch(`${OLLAMA_URL}/api/tags`, { headers: ollamaHeaders() });
  if (!upstream.ok) {
    const detail = await upstream.text();
    return sendJson(res, upstream.status, { error: `Ollama responded ${upstream.status}`, detail });
  }
  const data = await upstream.json();
  const models = (data.models ?? []).map((m) => ({
    name: m.name,
    model: m.model ?? m.name,
    size: m.size,
    details: m.details ?? {},
    capabilities: m.capabilities ?? []
  }));
  sendJson(res, 200, { models });
}

async function handleChat(req, res) {
  let payload;
  try {
    payload = JSON.parse(await readBody(req));
  } catch (err) {
    return sendJson(res, err.statusCode ?? 400, { error: err.message ?? 'Invalid JSON body' });
  }

  if (!payload || typeof payload !== 'object') {
    return sendJson(res, 400, { error: 'Expected a JSON object body' });
  }
  if (typeof payload.model !== 'string' || !payload.model.trim()) {
    return sendJson(res, 400, { error: 'Missing "model"' });
  }
  if (!Array.isArray(payload.messages) || payload.messages.length === 0) {
    return sendJson(res, 400, { error: 'Missing "messages"' });
  }

  const upstreamBody = {
    model: payload.model,
    messages: payload.messages.map(({ role, content, images }) => {
      const msg = { role, content: typeof content === 'string' ? content : '' };
      if (Array.isArray(images) && images.length) msg.images = images;
      return msg;
    }),
    stream: true
  };
  if (payload.options && typeof payload.options === 'object') upstreamBody.options = payload.options;
  if (typeof payload.system === 'string' && payload.system.trim()) upstreamBody.system = payload.system;
  if (typeof payload.think === 'boolean') upstreamBody.think = payload.think;
  if (payload.keep_alive !== undefined) upstreamBody.keep_alive = payload.keep_alive;

  // Abort the upstream request if the browser hangs up (user pressed Stop).
  const controller = new AbortController();
  res.on('close', () => controller.abort());

  let upstream;
  try {
    upstream = await fetch(`${OLLAMA_URL}/api/chat`, {
      method: 'POST',
      headers: ollamaHeaders({ 'content-type': 'application/json' }),
      body: JSON.stringify(upstreamBody),
      signal: controller.signal
    });
  } catch (err) {
    if (controller.signal.aborted) return;
    return sendJson(res, 502, {
      error: `Could not reach Ollama at ${OLLAMA_URL}. Is "ollama serve" running?`,
      detail: err.message
    });
  }

  if (!upstream.ok || !upstream.body) {
    const detail = await upstream.text().catch(() => '');
    let message = `Ollama responded ${upstream.status}`;
    try {
      const parsed = JSON.parse(detail);
      if (parsed?.error) message = parsed.error;
    } catch {
      /* keep the default message */
    }
    return sendJson(res, upstream.status || 502, { error: message, detail });
  }

  res.writeHead(200, {
    'content-type': 'application/x-ndjson; charset=utf-8',
    'cache-control': 'no-cache, no-transform',
    'x-accel-buffering': 'no',
    connection: 'keep-alive',
    'x-ollama-model': encodeURIComponent(upstreamBody.model)
  });
  res.flushHeaders?.();

  try {
    await pipeline(Readable.fromWeb(upstream.body), res);
  } catch (err) {
    if (!controller.signal.aborted) {
      // Headers are already sent; just make sure the socket is closed cleanly.
      res.destroy(err);
    }
  }
}

async function handleHealth(res) {
  let ok = false;
  let detail = '';
  try {
    const upstream = await fetch(`${OLLAMA_URL}/api/tags`, { headers: ollamaHeaders() });
    ok = upstream.ok;
    if (!ok) detail = String(upstream.status);
  } catch (err) {
    detail = err.message;
  }
  sendJson(res, 200, { ok, ollama: OLLAMA_URL, detail });
}

/* -------------------------------------------------------------- static files */

async function serveStatic(req, res, pathname) {
  let relative;
  try {
    relative = decodeURIComponent(pathname);
  } catch {
    return sendJson(res, 400, { error: 'Malformed path' });
  }
  if (relative === '/' || relative === '') relative = '/index.html';

  const filePath = path.join(PUBLIC_DIR, path.normalize(relative));
  const resolved = path.resolve(filePath);
  if (resolved !== PUBLIC_DIR && !resolved.startsWith(PUBLIC_DIR + path.sep)) {
    return sendJson(res, 403, { error: 'Forbidden' });
  }

  let stat;
  try {
    stat = await fs.promises.stat(resolved);
  } catch {
    return sendJson(res, 404, { error: 'Not found' });
  }
  if (stat.isDirectory()) return sendJson(res, 404, { error: 'Not found' });

  const type = MIME[path.extname(resolved).toLowerCase()] ?? 'application/octet-stream';
  res.writeHead(200, {
    'content-type': type,
    'content-length': stat.size,
    'cache-control': 'no-cache',
    'last-modified': stat.mtime.toUTCString()
  });
  if (req.method === 'HEAD') return res.end();

  const stream = fs.createReadStream(resolved);
  stream.on('error', () => res.destroy());
  stream.pipe(res);
}

/* -------------------------------------------------------------------- server */

const server = http.createServer((req, res) => {
  const url = new URL(req.url ?? '/', `http://${req.headers.host ?? 'localhost'}`);
  const { pathname } = url;
  const method = req.method ?? 'GET';

  res.setHeader('x-content-type-options', 'nosniff');
  res.setHeader('referrer-policy', 'no-referrer');

  const fail = (err) => {
    const status = err?.statusCode ?? 500;
    if (res.headersSent) return res.destroy();
    sendJson(res, status, { error: err?.message ?? 'Internal server error' });
  };

  try {
    if (pathname.startsWith('/api/')) {
      if (pathname === '/api/health' && method === 'GET') return void handleHealth(res).catch(fail);
      if (pathname === '/api/models' && method === 'GET') return void handleModels(res).catch(fail);
      if (pathname === '/api/chat' && method === 'POST') return void handleChat(req, res).catch(fail);
      if (pathname === '/api/chat' && method !== 'POST') {
        return sendJson(res, 405, { error: 'Method not allowed' });
      }
      return sendJson(res, 404, { error: 'Unknown API endpoint' });
    }

    if (method !== 'GET' && method !== 'HEAD') {
      return sendJson(res, 405, { error: 'Method not allowed' });
    }
    return void serveStatic(req, res, pathname).catch(fail);
  } catch (err) {
    fail(err);
  }
});

server.headersTimeout = 0;
server.requestTimeout = 0;
server.keepAliveTimeout = 65_000;

/** Listen on `port`, falling back to the next free port when it is busy. */
function listen(port, attempts = 20) {
  const onError = (err) => {
    server.off('listening', onListening);
    if (err.code === 'EADDRINUSE' && AUTO_PORT && attempts > 0) {
      console.warn(`  Port ${port} is busy, trying ${port + 1}…`);
      listen(port + 1, attempts - 1);
      return;
    }
    if (err.code === 'EADDRINUSE') {
      console.error(`\n  Port ${port} is already in use.\n  Try: PORT=3100 npm start\n`);
    } else if (err.code === 'EACCES') {
      console.error(`\n  Permission denied for port ${port}. Try a port above 1024.\n`);
    } else {
      console.error('\n  Failed to start server:', err.message, '\n');
    }
    process.exit(1);
  };

  const onListening = () => {
    server.off('error', onError);
    console.log(`\n  Ollama Chat running at  http://${HOST}:${port}`);
    console.log(`  Proxying to Ollama at   ${OLLAMA_URL}`);
    console.log(`  Press Ctrl+C to stop\n`);
  };

  server.once('error', onError);
  server.once('listening', onListening);
  server.listen(port, HOST);
}

listen(PORT);

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 2000).unref();
  });
}
