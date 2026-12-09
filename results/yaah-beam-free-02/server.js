const http = require('http');
const fs = require('fs');
const path = require('path');

const OLLAMA = (process.env.OLLAMA_HOST || 'http://127.0.0.1:11434').replace(/\/$/, '');
const _ou = new URL(OLLAMA);
const OLLAMA_HOSTNAME = _ou.hostname;
const OLLAMA_PORT = Number(_ou.port) || (_ou.protocol === 'https:' ? 443 : 80);
const OLLAMA_HOST_HEADER = _ou.host;
const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || '0.0.0.0';
const ROOT = path.join(__dirname, 'public');

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.txt': 'text/plain; charset=utf-8',
};

function safePath(urlPath) {
  const decoded = decodeURIComponent(urlPath.split('?')[0]);
  const resolved = path.resolve(ROOT, '.' + decoded);
  if (resolved !== ROOT && !resolved.startsWith(ROOT + path.sep)) return null;
  return resolved;
}

function proxyToOllama(req, res, upstreamPath) {
  // upstreamPath is the full request path (e.g. /api/tags). Forward as-is.
  const headers = { ...req.headers };
  delete headers.host;
  delete headers.connection;
  delete headers['content-length'];
  headers.host = OLLAMA_HOST_HEADER;

  const proxyReq = http.request(
    {
      hostname: OLLAMA_HOSTNAME,
      port: OLLAMA_PORT,
      path: upstreamPath,
      method: req.method,
      headers,
      agent: false,
    },
    (proxyRes) => {
      const outHeaders = { ...proxyRes.headers };
      delete outHeaders['content-length'];
      res.writeHead(proxyRes.statusCode || 502, outHeaders);
      proxyRes.pipe(res);
      proxyRes.on('error', () => {
        try { res.end(); } catch (_) {}
      });
    }
  );

  proxyReq.on('error', (err) => {
    if (!res.headersSent) {
      res.writeHead(502, { 'Content-Type': 'application/json' });
    }
    try { res.end(JSON.stringify({ error: 'Ollama unreachable: ' + err.message })); } catch (_) {}
  });

  req.pipe(proxyReq);
  req.on('end', () => { try { proxyReq.end(); } catch(_) {} });
}

const server = http.createServer((req, res) => {
  const url = req.url || '/';

  if (url === '/api/health') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true, ollama: OLLAMA }));
    return;
  }

  if (url.startsWith('/api/')) {
    // Keep the /api prefix; Ollama endpoints live under /api.
    proxyToOllama(req, res, url);
    return;
  }

  let filePath = safePath(url);
  if (!filePath) {
    res.writeHead(403);
    res.end('Forbidden');
    return;
  }
  if (url === '/' || url.startsWith('/?')) {
    filePath = path.join(ROOT, 'index.html');
  }
  fs.stat(filePath, (err, stat) => {
    if (err || !stat.isFile()) {
      const index = path.join(ROOT, 'index.html');
      fs.readFile(index, (e, data) => {
        if (e) {
          res.writeHead(404);
          res.end('Not found');
          return;
        }
        res.writeHead(200, { 'Content-Type': MIME['.html'] });
        res.end(data);
      });
      return;
    }
    const ext = path.extname(filePath).toLowerCase();
    const type = MIME[ext] || 'application/octet-stream';
    res.writeHead(200, { 'Content-Type': type });
    fs.createReadStream(filePath).pipe(res);
  });
});

server.listen(PORT, HOST, () => {
  console.log('Ollama browser chat running on http://' + HOST + ':' + PORT);
  console.log('Proxying to Ollama at ' + OLLAMA);
});

server.on('error', (err) => {
  console.error('Server error:', err);
  process.exit(1);
});
