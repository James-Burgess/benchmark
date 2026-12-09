// Ollama browser chat client
const $ = (s) => document.querySelector(s);

const state = {
  model: null,
  models: [],
  messages: [],
  images: [],
  abortController: null,
  busy: false,
};

const els = {
  modelSelect: $('#modelSelect'),
  refreshModels: $('#refreshModels'),
  systemPrompt: $('#systemPrompt'),
  streamToggle: $('#streamToggle'),
  thinkToggle: $('#thinkToggle'),
  temperature: $('#temperature'),
  tempVal: $('#tempVal'),
  statusDot: $('#statusDot'),
  statusText: $('#statusText'),
  messages: $('#messages'),
  input: $('#input'),
  sendBtn: $('#sendBtn'),
  stopBtn: $('#stopBtn'),
  imageInput: $('#imageInput'),
  imagePreview: $('#imagePreview'),
  newChatBtn: $('#newChatBtn'),
  clearChat: $('#clearChat'),
  chatTitle: $('#chatTitle'),
  toggleSidebar: $('#toggleSidebar'),
};

const STORAGE_KEY = 'ollama-chat:v1';
function loadSettings() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const d = JSON.parse(raw);
    if (d.systemPrompt != null) els.systemPrompt.value = d.systemPrompt;
    if (d.temperature != null) { els.temperature.value = d.temperature; els.tempVal.textContent = d.temperature; }
    if (d.stream != null) els.streamToggle.checked = d.stream;
    if (d.think != null) els.thinkToggle.checked = d.think;
    if (d.model) state.model = d.model;
  } catch (_) {}
}
function saveSettings() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      systemPrompt: els.systemPrompt.value,
      temperature: els.temperature.value,
      stream: els.streamToggle.checked,
      think: els.thinkToggle.checked,
      model: els.modelSelect.value,
    }));
  } catch (_) {}
}

async function checkHealth() {
  try {
    const r = await fetch('/api/health');
    if (!r.ok) throw new Error('bad status');
    els.statusDot.classList.remove('err');
    els.statusDot.classList.add('ok');
    els.statusText.textContent = 'Ollama connected';
    return true;
  } catch (e) {
    els.statusDot.classList.remove('ok');
    els.statusDot.classList.add('err');
    els.statusText.textContent = 'Ollama unreachable';
    return false;
  }
}

async function loadModels() {
  els.modelSelect.innerHTML = '';
  try {
    const r = await fetch('/api/tags');
    if (!r.ok) throw new Error('tags failed');
    const d = await r.json();
    state.models = (d.models || []).map(m => m.name);
    if (state.models.length === 0) {
      const opt = document.createElement('option');
      opt.textContent = 'No models found';
      els.modelSelect.appendChild(opt);
      return;
    }
    for (const m of state.models) {
      const opt = document.createElement('option');
      opt.value = m;
      opt.textContent = m;
      els.modelSelect.appendChild(opt);
    }
    if (state.model && state.models.includes(state.model)) {
      els.modelSelect.value = state.model;
    } else {
      els.modelSelect.value = state.models[0];
    }
    state.model = els.modelSelect.value;
    saveSettings();
  } catch (e) {
    const opt = document.createElement('option');
    opt.textContent = 'Failed to load models';
    els.modelSelect.appendChild(opt);
  }
}

function escapeHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function renderMarkdown(text) {
  const codeBlockRe = /```(\w*)\n([\s\S]*?)```/g;
  const segments = [];
  let last = 0;
  let m;
  while ((m = codeBlockRe.exec(text)) !== null) {
    if (m.index > last) segments.push({ type: 'text', content: text.slice(last, m.index) });
    segments.push({ type: 'code', lang: m[1], content: m[2] });
    last = m.index + m[0].length;
  }
  if (last < text.length) segments.push({ type: 'text', content: text.slice(last) });

  let html = '';
  for (const seg of segments) {
    if (seg.type === 'code') {
      html += '<pre><code>' + escapeHtml(seg.content.replace(/\n$/, '')) + '</code></pre>';
    } else {
      html += renderInline(seg.content);
    }
  }
  return html;
}

function renderInline(text) {
  const lines = text.split('\n');
  let html = '';
  let inList = false;
  let para = [];
  function flushPara() {
    if (para.length) {
      html += '<p>' + para.join('<br>') + '</p>';
      para = [];
    }
  }
  for (const line of lines) {
    const listMatch = line.match(/^\s*[-*]\s+(.*)$/);
    if (listMatch) {
      flushPara();
      if (!inList) { html += '<ul>'; inList = true; }
      html += '<li>' + inlineFormat(listMatch[1]) + '</li>';
    } else if (line.trim() === '') {
      if (inList) { html += '</ul>'; inList = false; }
      flushPara();
    } else {
      if (inList) { html += '</ul>'; inList = false; }
      para.push(inlineFormat(line));
    }
  }
  if (inList) html += '</ul>';
  flushPara();
  return html;
}

function inlineFormat(s) {
  s = escapeHtml(s);
  s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/\*([^*]+)\*/g, '<em>$1</em>');
  return s;
}

function addMessage(role, content, images, thinking) {
  const wrap = document.createElement('div');
  wrap.className = 'msg ' + role;
  const roleEl = document.createElement('div');
  roleEl.className = 'role';
  roleEl.textContent = role === 'user' ? 'You' : 'Assistant';
  wrap.appendChild(roleEl);

  if (images && images.length) {
    const imgs = document.createElement('div');
    imgs.className = 'images';
    for (const img of images) {
      const i = document.createElement('img');
      i.src = 'data:image/*;base64,' + img;
      imgs.appendChild(i);
    }
    wrap.appendChild(imgs);
  }

  if (thinking) {
    const t = document.createElement('div');
    t.className = 'thinking';
    t.textContent = thinking;
    wrap.appendChild(t);
  }

  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.innerHTML = content ? renderMarkdown(content) : '';
  wrap.appendChild(bubble);

  els.messages.appendChild(wrap);
  scrollToBottom();
  return { wrap, bubble };
}

function scrollToBottom() {
  els.messages.scrollTop = els.messages.scrollHeight;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => {
      const res = r.result;
      const idx = res.indexOf(',');
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    r.onerror = reject;
    r.readAsDataURL(file);
  });
}

async function handleImageFiles(files) {
  for (const f of files) {
    if (!f.type.startsWith('image/')) continue;
    const b64 = await fileToBase64(f);
    state.images.push(b64);
  }
  renderImagePreview();
}

function renderImagePreview() {
  els.imagePreview.innerHTML = '';
  state.images.forEach((img, idx) => {
    const thumb = document.createElement('div');
    thumb.className = 'thumb';
    const i = document.createElement('img');
    i.src = 'data:image/*;base64,' + img;
    thumb.appendChild(i);
    const btn = document.createElement('button');
    btn.textContent = 'x';
    btn.onclick = () => { state.images.splice(idx, 1); renderImagePreview(); };
    thumb.appendChild(btn);
    els.imagePreview.appendChild(thumb);
  });
}

function setBusy(b) {
  state.busy = b;
  els.sendBtn.hidden = b;
  els.stopBtn.hidden = !b;
  els.input.disabled = b;
}

function buildMessages() {
  const msgs = [];
  const sys = els.systemPrompt.value.trim();
  if (sys) msgs.push({ role: 'system', content: sys });
  for (const m of state.messages) msgs.push(m);
  return msgs;
}

async function sendMessage() {
  if (state.busy) return;
  const text = els.input.value.trim();
  if (!text && state.images.length === 0) return;

  const userMsg = { role: 'user', content: text };
  if (state.images.length) userMsg.images = [...state.images];
  state.messages.push(userMsg);

  addMessage('user', text, state.images.length ? state.images : null);

  els.input.value = '';
  autoResize();
  state.images = [];
  renderImagePreview();

  setBusy(true);
  state.abortController = new AbortController();

  const model = els.modelSelect.value;
  state.model = model;
  saveSettings();

  const payload = {
    model,
    messages: buildMessages(),
    stream: els.streamToggle.checked,
    options: { temperature: Number(els.temperature.value) },
  };

  if (els.thinkToggle.checked) payload.think = true;

  const assistantContainer = addMessage('assistant', '', null);
  const bubble = assistantContainer.bubble;
  let fullContent = '';
  let thinking = '';
  let thinkingEl = null;

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: state.abortController.signal,
    });

    if (!res.ok) {
      const errText = await res.text();
      bubble.innerHTML = '<span style="color:var(--danger)">Error: ' + escapeHtml(errText || res.statusText) + '</span>';
      throw new Error(errText);
    }

    if (els.streamToggle.checked && res.body) {
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop();
        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;
          let obj;
          try { obj = JSON.parse(trimmed); } catch (_) { continue; }
          if (obj.message) {
            if (obj.message.thinking) {
              thinking += obj.message.thinking;
              if (!thinkingEl) {
                thinkingEl = document.createElement('div');
                thinkingEl.className = 'thinking';
                bubble.parentNode.insertBefore(thinkingEl, bubble);
              }
              thinkingEl.textContent = thinking;
            }
            if (obj.message.content) {
              fullContent += obj.message.content;
              bubble.innerHTML = renderMarkdown(fullContent);
              scrollToBottom();
            }
          }
        }
      }
      if (buffer.trim()) {
        try {
          const obj = JSON.parse(buffer.trim());
          if (obj.message) {
            if (obj.message.thinking) thinking += obj.message.thinking;
            if (obj.message.content) fullContent += obj.message.content;
          }
        } catch (_) {}
      }
    } else {
      const data = await res.json();
      if (data.message) {
        if (data.message.thinking) thinking = data.message.thinking;
        fullContent = data.message.content || '';
      }
      if (thinking) {
        thinkingEl = document.createElement('div');
        thinkingEl.className = 'thinking';
        thinkingEl.textContent = thinking;
        bubble.parentNode.insertBefore(thinkingEl, bubble);
      }
      bubble.innerHTML = renderMarkdown(fullContent);
    }

    state.messages.push({ role: 'assistant', content: fullContent });

    if (state.messages.length <= 2) {
      els.chatTitle.textContent = (text || 'Image').slice(0, 40);
    }
  } catch (e) {
    if (e.name === 'AbortError') {
      bubble.innerHTML = renderMarkdown(fullContent) + '\n\n<span style="color:var(--muted)">[stopped]</span>';
      state.messages.push({ role: 'assistant', content: fullContent });
    } else {
      console.error(e);
      if (!fullContent) bubble.innerHTML = '<span style="color:var(--danger)">Request failed: ' + escapeHtml(e.message) + '</span>';
    }
  } finally {
    setBusy(false);
    state.abortController = null;
    scrollToBottom();
  }
}

function autoResize() {
  const ta = els.input;
  ta.style.height = 'auto';
  ta.style.height = Math.min(ta.scrollHeight, 200) + 'px';
}

els.sendBtn.addEventListener('click', sendMessage);
els.stopBtn.addEventListener('click', () => {
  if (state.abortController) state.abortController.abort();
});
els.input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});
els.input.addEventListener('input', autoResize);

els.imageInput.addEventListener('change', async (e) => {
  await handleImageFiles(e.target.files);
  e.target.value = '';
});

els.newChatBtn.addEventListener('click', () => {
  state.messages = [];
  els.messages.innerHTML = '';
  els.chatTitle.textContent = 'New chat';
  state.images = [];
  renderImagePreview();
});

els.clearChat.addEventListener('click', () => {
  state.messages = [];
  els.messages.innerHTML = '';
  els.chatTitle.textContent = 'New chat';
});

els.toggleSidebar.addEventListener('click', () => {
  document.querySelector('.sidebar').classList.toggle('open');
});

els.modelSelect.addEventListener('change', () => { state.model = els.modelSelect.value; saveSettings(); });
els.refreshModels.addEventListener('click', loadModels);
els.systemPrompt.addEventListener('change', saveSettings);
els.streamToggle.addEventListener('change', saveSettings);
els.thinkToggle.addEventListener('change', saveSettings);
els.temperature.addEventListener('input', () => { els.tempVal.textContent = els.temperature.value; saveSettings(); });

document.addEventListener('paste', async (e) => {
  if (!e.clipboardData) return;
  const files = [];
  for (const item of e.clipboardData.items) {
    if (item.type.startsWith('image/')) {
      const f = item.getAsFile();
      if (f) files.push(f);
    }
  }
  if (files.length) await handleImageFiles(files);
});

(async function init() {
  loadSettings();
  els.tempVal.textContent = els.temperature.value;
  await checkHealth();
  await loadModels();
  setInterval(checkHealth, 15000);
})();
