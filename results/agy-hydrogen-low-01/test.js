const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { createServer } = require('./server');

function listen(server) {
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve(`http://127.0.0.1:${addr.port}`);
    });
  });
}

function close(server) {
  return new Promise((resolve) => server.close(resolve));
}

test('serves static files and health endpoint', async () => {
  const appServer = createServer();
  const baseUrl = await listen(appServer);

  try {
    const healthRes = await fetch(`${baseUrl}/health`);
    assert.equal(healthRes.status, 200);
    const health = await healthRes.json();
    assert.equal(health.ok, true);

    const indexRes = await fetch(`${baseUrl}/`);
    assert.equal(indexRes.status, 200);
    const html = await indexRes.text();
    assert.match(html, /<title>Ollama Chat<\/title>/);

    const jsRes = await fetch(`${baseUrl}/app.js`);
    assert.equal(jsRes.status, 200);

    const cssRes = await fetch(`${baseUrl}/styles.css`);
    assert.equal(cssRes.status, 200);
  } finally {
    await close(appServer);
  }
});

test('proxies /api/tags and streaming /api/chat to Ollama', async () => {
  const mockOllama = http.createServer((req, res) => {
    if (req.url === '/api/tags') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ models: [{ name: 'llama3.2:latest' }] }));
      return;
    }

    if (req.url === '/api/chat' && req.method === 'POST') {
      res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
      res.write(JSON.stringify({ message: { role: 'assistant', content: 'Hello ' }, done: false }) + '\n');
      res.write(JSON.stringify({ message: { role: 'assistant', content: 'world!' }, done: true }) + '\n');
      res.end();
      return;
    }

    res.writeHead(404);
    res.end();
  });

  const ollamaUrl = await listen(mockOllama);
  const appServer = createServer();
  const baseUrl = await listen(appServer);

  try {
    const tagsRes = await fetch(`${baseUrl}/api/tags`, {
      headers: { 'X-Ollama-Url': ollamaUrl },
    });
    assert.equal(tagsRes.status, 200);
    const tags = await tagsRes.json();
    assert.equal(tags.models[0].name, 'llama3.2:latest');

    const chatRes = await fetch(`${baseUrl}/api/chat`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Ollama-Url': ollamaUrl,
      },
      body: JSON.stringify({
        model: 'llama3.2:latest',
        messages: [{ role: 'user', content: 'Hi' }],
        stream: true,
      }),
    });
    assert.equal(chatRes.status, 200);
    const body = await chatRes.text();
    const lines = body.trim().split('\n').map((l) => JSON.parse(l));
    assert.equal(lines.length, 2);
    assert.equal(lines[0].message.content + lines[1].message.content, 'Hello world!');
  } finally {
    await close(appServer);
    await close(mockOllama);
  }
});

test('returns 502 JSON error when Ollama is unreachable', async () => {
  const appServer = createServer();
  const baseUrl = await listen(appServer);

  try {
    const res = await fetch(`${baseUrl}/api/tags`, {
      headers: { 'X-Ollama-Url': 'http://127.0.0.1:1' },
    });
    assert.equal(res.status, 502);
    const body = await res.json();
    assert.match(body.error, /Cannot connect to Ollama/);
  } finally {
    await close(appServer);
  }
});
