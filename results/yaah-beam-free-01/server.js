const express = require('express');
const cors = require('cors');
const path = require('path');

const OLLAMA = process.env.OLLAMA_HOST || 'http://127.0.0.1:11434'
const PORT = process.env.PORT || 3000;

const app = express();
app.use(cors());
app.use(express.json({ limit: '50mb' }));
app.use(express.static(path.join(__dirname, 'public')));

// List models
app.get('/api/models', async (req, res) => {
  try {
    const r = await fetch(`${OLLAMA}/api/tags`);
    if (!r.ok) throw new Error(`Ollama ${r.status}`);
    const data = await r.json();
    res.json(data.models || []);
  } catch (e) {
    res.status(502).json({ error: e.message });
  }
});

// Chat (non-streaming + streaming via ?stream=1)
app.post('/api/chat', async (req, res) => {
  const { model, messages, stream, think } = req.body || {};
  if (!model || !Array.isArray(messages)) {
    return res.status(400).json({ error: 'model and messages required' });
  }
  try {
    const r = await fetch(`${OLLAMA}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model, messages, stream: !!stream, think: think === true, options: { num_predict: 512 } }),
    });

    if (!r.ok) {
      const txt = await r.text();
      return res.status(r.status).send(txt);
    }

    if (stream) {
      res.setHeader('Content-Type', 'text/event-stream');
      res.setHeader('Cache-Control', 'no-cache');
      res.setHeader('Connection', 'keep-alive');
      const reader = r.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        // Ollama streams newline-delimited JSON objects
        let idx;
        while ((idx = buf.indexOf('\n')) !== -1) {
          const line = buf.slice(0, idx).trim();
          buf = buf.slice(idx + 1);
          if (!line) continue;
          try {
            const obj = JSON.parse(line);
            if (obj.message && obj.message.content) {
              res.write(`data: ${JSON.stringify({ content: obj.message.content })}\n\n`);
            }
            if (obj.done) {
              res.write(`data: ${JSON.stringify({ done: true })}\n\n`);
            }
          } catch (_) { /* partial */ }
        }
      }
      res.end();
    } else {
      const data = await r.json();
      res.json(data);
    }
  } catch (e) {
    res.status(502).json({ error: e.message });
  }
});

// Generate embeddings-ish not needed. Pull model proxy optional.
app.listen(PORT, () => {
  console.log(`Ollama chat running at http://localhost:${PORT}`);
  console.log(`Ollama backend: ${OLLAMA}`);
});
