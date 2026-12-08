/**
 * Ollama Chat — browser client.
 *
 * Everything is local: conversations live in localStorage, and all inference
 * requests go to the tiny Node proxy in ../server.js, which forwards them to
 * your Ollama daemon (avoiding browser CORS restrictions).
 */

/* ------------------------------------------------------------------ state */

const STORAGE_KEY = 'ollama-chat:v1';
const MAX_CONVERSATIONS = 200;

const store = {
  conversations: [],
  activeId: null,
  settings: { model: '', system: '', theme: 'dark', think: true }
};

let models = [];
let isStreaming = false;
let abortController = null;

/* ---------------------------------------------------------------- elements */

const el = {
  convList: document.getElementById('conv-list'),
  newChat: document.getElementById('new-chat'),
  modelSelect: document.getElementById('model-select'),
  refreshModels: document.getElementById('refresh-models'),
  toggleThink: document.getElementById('toggle-think'),
  systemPrompt: document.getElementById('system-prompt'),
  messages: document.getElementById('messages'),
  composer: document.getElementById('composer'),
  input: document.getElementById('input'),
  send: document.getElementById('send'),
  stop: document.getElementById('stop'),
  status: document.getElementById('status'),
  statusText: document.getElementById('status-text'),
  toast: document.getElementById('toast'),
  hint: document.getElementById('hint'),
  exportChat: document.getElementById('export-chat'),
  toggleTheme: document.getElementById('toggle-theme'),
  toggleSidebar: document.getElementById('toggle-sidebar'),
  closeSidebar: document.getElementById('close-sidebar'),
  scrim: document.getElementById('scrim'),
  tplMessage: document.getElementById('tpl-message')
};

const DEFAULT_HINT = 'Runs entirely against your local Ollama daemon.';

/* ----------------------------------------------------------------- helpers */

function uid() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  return `id-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeUrl(raw) {
  const url = String(raw).trim();
  if (/^(https?:|mailto:|tel:)/i.test(url)) return escapeHtml(url);
  if (/^[#/]/.test(url) || !url.includes(':')) return escapeHtml(url);
  return '#';
}

let toastTimer = 0;
function toast(message, kind = 'info') {
  el.toast.textContent = message;
  el.toast.dataset.kind = kind;
  el.toast.dataset.show = 'true';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.toast.dataset.show = 'false';
  }, kind === 'error' ? 6000 : 2600);
}

function setStatus(state, text) {
  el.status.dataset.state = state;
  el.statusText.textContent = text;
}

/* --------------------------------------------------------------- markdown */

function renderMarkdown(source) {
  const text = String(source ?? '');
  const codeBlocks = [];

  // 1. Extract fenced code. An unterminated fence (streaming response) runs to
  //    the end of the text, which produces sensible live output.
  const withPlaceholders = text.replace(/```([^\n`]*)\n?([\s\S]*?)(?:```|$)/g, (_m, lang, code) => {
    const language = String(lang).trim().split(/\s+/)[0] || 'text';
    const index = codeBlocks.length;
    codeBlocks.push(
      `<pre><div class="code-head"><span>${escapeHtml(language)}</span>` +
        `<button type="button" class="code-copy" data-code="${index}">Copy</button></div>` +
        `<code>${escapeHtml(String(code).replace(/\n$/, ''))}</code></pre>`
    );
    return `\n\n\u0000CB${index}\u0000\n\n`;
  });

  // 2. Escape everything else *before* adding any markup.
  const lines = escapeHtml(withPlaceholders).split('\n');

  const inline = (input) => {
    const inlineCodes = [];
    // `\u0001` shields code spans from later emphasis/link rules.
    let out = input.replace(/`([^`\n]+)`/g, (_m, code) => {
      inlineCodes.push(`<code>${code}</code>`);
      return `\u0001IC${inlineCodes.length - 1}\u0001`;
    });

    out = out
      .replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)/g, (m, alt, src) => {
        const url = safeUrl(src);
        return url === '#' ? alt : `<img src="${url}" alt="${alt}" loading="lazy" />`;
      })
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, label, href) => {
        const url = safeUrl(href);
        return url === '#' ? label : `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
      })
      .replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[\s(])\*([^*\n]+)\*/g, '$1<em>$2</em>')
      .replace(/(^|[\s(])_([^_\n]+)_(?=[\s).,!?;:]|$)/g, '$1<em>$2</em>')
      .replace(/~~([^~]+)~~/g, '<del>$1</del>')
      .replace(/ {2,}\n/g, '<br />\n');

    return out.replace(/\u0001IC(\d+)\u0001/g, (_m, index) => inlineCodes[Number(index)] ?? '');
  };

  const isTableSeparator = (line) =>
    typeof line === 'string' && line.includes('-') && /^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/.test(line);

  const startsTable = (index) => {
    const line = lines[index];
    const next = lines[index + 1];
    return Boolean(line && next) && line.includes('|') && isTableSeparator(next);
  };

  const splitRow = (line) =>
    line
      .replace(/^\s*\|/, '')
      .replace(/\|\s*$/, '')
      .split('|')
      .map((cell) => cell.trim());

  const html = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) {
      i += 1;
      continue;
    }

    const placeholder = line.trim().match(/^\u0000CB(\d+)\u0000$/);
    if (placeholder) {
      html.push(codeBlocks[Number(placeholder[1])] ?? '');
      i += 1;
      continue;
    }

    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      html.push('<hr />');
      i += 1;
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      html.push(`<h${level}>${inline(heading[2].trim())}</h${level}>`);
      i += 1;
      continue;
    }

    if (startsTable(i)) {
      const header = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      html.push(
        `<table><thead><tr>${header.map((c) => `<th>${inline(c)}</th>`).join('')}</tr></thead>` +
          `<tbody>${rows.map((row) => `<tr>${row.map((c) => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`
      );
      continue;
    }

    if (/^\s*&gt;\s?/.test(line)) {
      const quoted = [];
      while (i < lines.length && /^\s*&gt;\s?/.test(lines[i])) {
        quoted.push(lines[i].replace(/^\s*&gt;\s?/, ''));
        i += 1;
      }
      html.push(`<blockquote>${inline(quoted.join('\n'))}</blockquote>`);
      continue;
    }

    if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
      const list = parseList(lines, i, inline);
      if (!list.markup) break;
      html.push(list.markup);
      i = list.nextIndex;
      continue;
    }

    const paragraph = [];
    while (i < lines.length) {
      const current = lines[i];
      if (
        !current.trim() ||
        /^\s*#{1,6}\s+/.test(current) ||
        /^\s*([-*+]|\d+[.)])\s+/.test(current) ||
        /^\s*&gt;\s?/.test(current) ||
        /^\s*([-*_])(\s*\1){2,}\s*$/.test(current) ||
        /^\u0000CB\d+\u0000$/.test(current.trim()) ||
        startsTable(i)
      ) {
        break;
      }
      paragraph.push(current);
      i += 1;
    }
    if (paragraph.length) html.push(`<p>${inline(paragraph.join('\n'))}</p>`);
    else i += 1; // Defensive: never spin on an unconsumed line.
  }

  return html.join('\n') || '<p></p>';
}

function parseList(lines, start, inline) {
  const firstLine = lines[start];
  const baseIndent = firstLine.match(/^(\s*)/)[1].length;
  const ordered = /^\s*\d+[.)]\s+/.test(firstLine);
  const items = [];
  let i = start;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) {
      const next = lines[i + 1];
      const nestedNext = next && /^\s*([-*+]|\d+[.)])\s+/.test(next);
      if (nestedNext && next.match(/^(\s*)/)[1].length >= baseIndent) {
        i += 1;
        continue;
      }
      break;
    }

    const bullet = line.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);

    if (!bullet) {
      const indent = line.match(/^(\s*)/)[1].length;
      if (indent < baseIndent || !items.length) break;
      items[items.length - 1].text.push(line.trim());
      i += 1;
      continue;
    }

    const indent = bullet[1].length;
    if (indent < baseIndent) break;

    if (indent > baseIndent) {
      if (!items.length) break;
      const nested = parseList(lines, i, inline);
      if (!nested.markup || nested.nextIndex <= i) break;
      items[items.length - 1].nested.push(nested.markup);
      i = nested.nextIndex;
      continue;
    }

    items.push({ text: [bullet[3]], nested: [] });
    i += 1;
  }

  const tag = ordered ? 'ol' : 'ul';
  const markup = items.length
    ? `<${tag}>${items
        .map((item) => `<li>${inline(item.text.join('\n'))}${item.nested.join('')}</li>`)
        .join('')}</${tag}>`
    : '';

  return { markup, nextIndex: i };
}

/* ------------------------------------------------------------ persistence */

function loadStore() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed?.conversations)) {
      store.conversations = parsed.conversations.filter(
        (c) => c && typeof c.id === 'string' && Array.isArray(c.messages)
      );
    }
    store.activeId = typeof parsed?.activeId === 'string' ? parsed.activeId : null;
    if (parsed?.settings && typeof parsed.settings === 'object') {
      store.settings = { ...store.settings, ...parsed.settings };
    }
  } catch (err) {
    console.warn('Could not read saved chats:', err);
  }
}

let saveTimer = 0;
function saveStore() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(store));
    } catch (err) {
      console.warn('Could not save chats:', err);
      toast('Storage full — could not save chats', 'error');
    }
  }, 200);
}

/* ---------------------------------------------------------- conversations */

function activeConversation() {
  return store.conversations.find((c) => c.id === store.activeId) ?? null;
}

function createConversation({ model } = {}) {
  const conversation = {
    id: uid(),
    title: 'New chat',
    model: model || store.settings.model || models[0]?.name || '',
    createdAt: Date.now(),
    updatedAt: Date.now(),
    messages: []
  };
  store.conversations.unshift(conversation);
  if (store.conversations.length > MAX_CONVERSATIONS) {
    store.conversations.length = MAX_CONVERSATIONS;
  }
  store.activeId = conversation.id;
  saveStore();
  return conversation;
}

function deleteConversation(id) {
  if (isStreaming) stopStreaming();
  const index = store.conversations.findIndex((c) => c.id === id);
  if (index === -1) return;
  store.conversations.splice(index, 1);
  if (store.activeId === id) store.activeId = store.conversations[0]?.id ?? null;
  saveStore();
  renderConversationList();
  renderMessages();
}

function setActiveConversation(id) {
  if (isStreaming) stopStreaming();
  store.activeId = id;
  saveStore();
  const conversation = activeConversation();
  if (conversation?.model && models.some((m) => m.name === conversation.model)) {
    store.settings.model = conversation.model;
    el.modelSelect.value = conversation.model;
  }
  renderConversationList();
  renderMessages();
  if (window.matchMedia('(max-width: 860px)').matches) setSidebar(false);
}

function renderConversationList() {
  el.convList.textContent = '';
  if (!store.conversations.length) {
    const empty = document.createElement('p');
    empty.className = 'conv-empty';
    empty.textContent = 'No chats yet.';
    el.convList.append(empty);
    return;
  }

  const fragment = document.createDocumentFragment();
  for (const conversation of store.conversations) {
    const item = document.createElement('div');
    item.className = 'conv-item';
    item.setAttribute('role', 'button');
    item.tabIndex = 0;
    item.dataset.id = conversation.id;
    if (conversation.id === store.activeId) item.setAttribute('aria-current', 'true');

    const title = document.createElement('span');
    title.className = 'conv-title';
    title.textContent = conversation.title || 'New chat';

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'conv-del';
    remove.textContent = '×';
    remove.title = 'Delete chat';
    remove.setAttribute('aria-label', `Delete ${title.textContent}`);

    item.append(title, remove);
    fragment.append(item);
  }
  el.convList.append(fragment);
}

/* --------------------------------------------------------------- rendering */

function renderAssistantContent(container, message) {
  container.textContent = '';

  if (message.thinking) {
    const details = document.createElement('details');
    details.className = 'thinking';
    if (message.thinkingDone === false) details.open = true;

    const summary = document.createElement('summary');
    summary.textContent = message.thinkingDone === false ? 'Thinking…' : 'Thought process';

    const body = document.createElement('div');
    body.className = 'thinking-body';
    body.textContent = message.thinking;

    details.append(summary, body);
    container.append(details);
  }

  if (message.error) {
    const error = document.createElement('p');
    error.className = 'msg-error';
    error.textContent = message.error;
    container.append(error);
  }

  const body = document.createElement('div');
  if (message.content) {
    body.innerHTML = renderMarkdown(message.content);
    if (message.streaming) {
      const cursor = document.createElement('span');
      cursor.className = 'cursor';
      body.append(cursor);
    }
  } else if (!message.error) {
    body.innerHTML = '<span class="thinking-dots"><span></span><span></span><span></span></span>';
  }
  if (body.childNodes.length) container.append(body);
}

function messageElement(message) {
  const node = el.tplMessage.content.firstElementChild.cloneNode(true);
  node.dataset.role = message.role;

  node.querySelector('.msg-avatar').textContent = message.role === 'user' ? 'You' : 'AI';
  node.querySelector('.msg-role').textContent = message.role === 'user' ? 'You' : 'Assistant';

  const content = node.querySelector('.msg-content');
  if (message.role === 'user') {
    content.textContent = message.content;
  } else {
    renderAssistantContent(content, message);
  }

  const stat = node.querySelector('.msg-stat');
  if (message.stats?.tokensPerSecond) {
    stat.textContent = `${Number(message.stats.tokensPerSecond).toFixed(1)} tok/s`;
  }

  if (message.role === 'user') {
    node.querySelector('.msg-actions').hidden = true;
  }

  return node;
}

function renderMessages() {
  el.messages.textContent = '';
  const conversation = activeConversation();

  if (!conversation || !conversation.messages.length) {
    el.messages.append(welcomeNode());
    return;
  }

  const fragment = document.createDocumentFragment();
  for (const message of conversation.messages) fragment.append(messageElement(message));
  el.messages.append(fragment);
  scrollToBottom('instant');
}

function welcomeNode() {
  const wrap = document.createElement('div');
  wrap.className = 'welcome';

  const heading = document.createElement('h1');
  heading.textContent = 'Chat with your local Ollama';

  const paragraph = document.createElement('p');
  paragraph.textContent =
    'Private by default — prompts never leave your machine. Pick a model above and start typing.';

  const chips = document.createElement('div');
  chips.className = 'chips';
  const suggestions = [
    'Explain how HTTP/2 multiplexing works',
    'Write a bash script that finds large files',
    'Summarise the SOLID principles in 5 bullets',
    'Refactor a function for readability'
  ];
  for (const suggestion of suggestions) {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'chip';
    chip.textContent = suggestion;
    chip.addEventListener('click', () => {
      el.input.value = suggestion;
      autosize();
      el.input.focus();
    });
    chips.append(chip);
  }

  wrap.append(heading, paragraph, chips);
  return wrap;
}

function scrollToBottom(behavior = 'smooth') {
  el.messages.scrollTo({ top: el.messages.scrollHeight, behavior });
}

function isNearBottom() {
  const { scrollTop, scrollHeight, clientHeight } = el.messages;
  return scrollHeight - scrollTop - clientHeight < 160;
}

function lastAssistantContent() {
  const nodes = el.messages.querySelectorAll('.msg[data-role="assistant"] .msg-content');
  return nodes.length ? nodes[nodes.length - 1] : null;
}

function paintAssistant(assistant) {
  const container = lastAssistantContent();
  if (!container) return;
  renderAssistantContent(container, assistant);
  const stat = container.closest('.msg')?.querySelector('.msg-stat');
  if (stat && assistant.stats?.tokensPerSecond) {
    stat.textContent = `${assistant.stats.tokensPerSecond.toFixed(1)} tok/s`;
  }
}

/* --------------------------------------------------------------- streaming */

async function streamChat({ model, messages, system, think, onDelta, signal }) {
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ model, messages, system, think }),
    signal
  });

  if (!response.ok || !response.body) {
    let message = `Request failed (HTTP ${response.status})`;
    try {
      const payload = await response.json();
      if (payload?.error) message = payload.error;
    } catch {
      /* keep the default message */
    }
    throw new Error(message);
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  let last = null;
  let finalPayload = null;

  const handleLine = (line) => {
    const trimmed = line.trim();
    if (!trimmed) return null;
    let payload;
    try {
      payload = JSON.parse(trimmed);
    } catch {
      return null; // Ignore partial/keepalive junk rather than killing the stream.
    }
    if (payload?.error) throw new Error(payload.error);
    last = payload;
    onDelta(payload);
    return payload;
  };

  // Once Ollama reports `done` the connection closes immediately. We keep reading
  // until the stream ends naturally instead of cancelling the reader — cancelling
  // shows up as a spurious net::ERR_ABORTED in the browser's network log.
  const readNext = (ms) =>
    Promise.race([
      reader.read(),
      new Promise((resolve) => setTimeout(() => resolve({ timedOut: true }), ms))
    ]);

  for (;;) {
    const result = finalPayload ? await readNext(2000) : await reader.read();

    if (result?.timedOut) {
      await reader.cancel().catch(() => {});
      break;
    }

    const { value, done } = result;
    if (done) break;

    buffer += value;
    let newline = buffer.indexOf('\n');
    while (newline >= 0) {
      const line = buffer.slice(0, newline);
      buffer = buffer.slice(newline + 1);
      const payload = handleLine(line);
      if (payload?.done) finalPayload = payload;
      newline = buffer.indexOf('\n');
    }
  }

  if (buffer.trim()) {
    const payload = handleLine(buffer);
    if (payload?.done) finalPayload = payload;
  }

  return finalPayload ?? last;
}

function summariseStats(payload) {
  if (!payload) return null;
  const tokens = Number(payload.eval_count ?? 0);
  const duration = Number(payload.eval_duration ?? 0);
  if (!tokens || !duration) return null;
  return { tokens, tokensPerSecond: tokens / (duration / 1e9) };
}

async function sendMessage(rawText) {
  const text = String(rawText ?? '').trim();
  if (!text || isStreaming) return;

  if (!models.length) {
    toast('No models available. Is Ollama running?', 'error');
    return;
  }

  const model = el.modelSelect.value || store.settings.model || models[0]?.name;
  if (!model) {
    toast('Pick a model first', 'error');
    return;
  }

  let conversation = activeConversation();
  if (!conversation) conversation = createConversation({ model });

  conversation.model = model;
  conversation.messages.push({ role: 'user', content: text, at: Date.now() });
  if (!conversation.title || conversation.title === 'New chat') {
    conversation.title = text.replace(/\s+/g, ' ').slice(0, 60);
  }
  conversation.updatedAt = Date.now();

  el.input.value = '';
  autosize();

  store.conversations.sort((a, b) => b.updatedAt - a.updatedAt);
  renderConversationList();

  const assistant = {
    role: 'assistant',
    content: '',
    thinking: '',
    thinkingDone: false,
    streaming: true,
    at: Date.now()
  };
  conversation.messages.push(assistant);
  renderMessages();

  await runCompletion(conversation, assistant, model);
}

async function runCompletion(conversation, assistant, model) {
  isStreaming = true;
  setComposerBusy(true);
  abortController = new AbortController();

  let frame = 0;
  let dirty = false;

  const schedulePaint = () => {
    dirty = true;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      if (!dirty) return;
      dirty = false;
      const stick = isNearBottom();
      paintAssistant(assistant);
      if (stick) scrollToBottom('instant');
    });
  };

  const system = el.systemPrompt.value.trim();
  const think = Boolean(store.settings.think);
  const history = conversation.messages
    .filter((m) => m !== assistant && (m.role === 'user' || m.role === 'assistant'))
    .filter((m) => !m.error && typeof m.content === 'string' && m.content !== '')
    .map((m) => ({ role: m.role, content: m.content }));

  try {
    const final = await streamChat({
      model,
      messages: history,
      system,
      think,
      signal: abortController.signal,
      onDelta: (payload) => {
        const delta = payload?.message;
        if (delta?.thinking) assistant.thinking += delta.thinking;
        if (delta?.content) {
          if (assistant.thinking && !assistant.thinkingDone) assistant.thinkingDone = true;
          assistant.content += delta.content;
        }
        if (payload?.done) {
          assistant.thinkingDone = true;
          assistant.stats = summariseStats(payload) ?? assistant.stats;
        }
        schedulePaint();
      }
    });

    if (final) assistant.stats = summariseStats(final) ?? assistant.stats;
  } catch (err) {
    if (err?.name === 'AbortError') {
      if (!assistant.content && !assistant.thinking) {
        const index = conversation.messages.indexOf(assistant);
        if (index !== -1) conversation.messages.splice(index, 1);
      } else if (assistant.content) {
        assistant.content += '\n\n*_(stopped)_*';
      }
    } else {
      assistant.error = err?.message ?? 'Request failed';
    }
  } finally {
    isStreaming = false;
    abortController = null;
    assistant.streaming = false;
    assistant.thinkingDone = true;
    conversation.updatedAt = Date.now();
    setComposerBusy(false);
    saveStore();

    if (frame) {
      cancelAnimationFrame(frame);
      frame = 0;
    }
    paintAssistant(assistant);
    renderConversationList();
  }
}

function setComposerBusy(busy) {
  el.stop.hidden = !busy;
  el.send.disabled = busy;
  el.send.textContent = busy ? 'Sending…' : 'Send';
}

function stopStreaming() {
  if (abortController) abortController.abort();
}

/* ------------------------------------------------------------------ models */

async function loadModels() {
  el.refreshModels.disabled = true;
  setStatus('checking', 'Checking Ollama…');
  try {
    const response = await fetch('/api/models', { headers: { accept: 'application/json' } });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error ?? `HTTP ${response.status}`);

    models = Array.isArray(payload.models) ? payload.models : [];
    renderModelOptions();

    if (models.length) {
      setStatus('ok', `Connected · ${models.length} model${models.length === 1 ? '' : 's'}`);
      el.hint.textContent = DEFAULT_HINT;
    } else {
      setStatus('down', 'Connected · no models pulled');
      el.hint.textContent = 'No models yet — run: ollama pull llama3.2';
    }
  } catch (err) {
    models = [];
    renderModelOptions();
    setStatus('down', 'Ollama unreachable');
    el.hint.textContent = 'Ollama is not reachable — start it with: ollama serve';
    console.warn('Could not load models:', err);
  } finally {
    el.refreshModels.disabled = false;
  }
}

function renderModelOptions() {
  const previous = el.modelSelect.value || store.settings.model;
  el.modelSelect.textContent = '';

  if (!models.length) {
    const option = document.createElement('option');
    option.value = '';
    option.textContent = 'No models found';
    el.modelSelect.append(option);
    el.modelSelect.disabled = true;
    return;
  }

  el.modelSelect.disabled = false;
  for (const model of models) {
    const option = document.createElement('option');
    option.value = model.name;
    const params = model.details?.parameter_size ? ` · ${model.details.parameter_size}` : '';
    option.textContent = `${model.name}${params}`;
    el.modelSelect.append(option);
  }

  const match = models.find((m) => m.name === previous) ?? models[0];
  el.modelSelect.value = match.name;
  store.settings.model = match.name;
  syncThinkButton();

  const conversation = activeConversation();
  if (conversation && !conversation.messages.length) conversation.model = match.name;
}

/** Enable/disable the "Think" toggle based on the selected model's capabilities. */
function syncThinkButton() {
  const name = el.modelSelect.value;
  const model = models.find((m) => m.name === name);
  const caps = model?.capabilities ?? [];
  const supported = caps.length === 0 ? true : caps.includes('thinking');

  el.toggleThink.hidden = !supported;
  el.toggleThink.disabled = !supported;
  const on = supported && store.settings.think !== false;
  el.toggleThink.dataset.on = String(on);
  el.toggleThink.setAttribute('aria-pressed', String(on));
  el.toggleThink.textContent = on ? 'Think' : 'No think';
}

/* ----------------------------------------------------------------- actions */

async function regenerate() {
  if (isStreaming) return;
  const conversation = activeConversation();
  if (!conversation || !conversation.messages.length) return;

  while (conversation.messages.length && conversation.messages.at(-1).role === 'assistant') {
    conversation.messages.pop();
  }
  if (!conversation.messages.length) {
    renderMessages();
    return;
  }

  const model = el.modelSelect.value || conversation.model || models[0]?.name;
  if (!model) {
    toast('Pick a model first', 'error');
    return;
  }

  const assistant = {
    role: 'assistant',
    content: '',
    thinking: '',
    thinkingDone: false,
    streaming: true,
    at: Date.now()
  };
  conversation.messages.push(assistant);
  renderMessages();
  await runCompletion(conversation, assistant, model);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('Copied to clipboard');
  } catch {
    const helper = document.createElement('textarea');
    helper.value = text;
    helper.style.position = 'fixed';
    helper.style.opacity = '0';
    document.body.append(helper);
    helper.select();
    try {
      document.execCommand('copy');
      toast('Copied to clipboard');
    } catch {
      toast('Copy failed', 'error');
    }
    helper.remove();
  }
}

function exportConversation() {
  const conversation = activeConversation();
  if (!conversation || !conversation.messages.length) {
    toast('Nothing to export yet');
    return;
  }
  const lines = [`# ${conversation.title}`, '', `_Model: ${conversation.model}_`, ''];
  for (const message of conversation.messages) {
    lines.push(
      `## ${message.role === 'user' ? 'You' : 'Assistant'}`,
      '',
      message.content || '',
      ''
    );
    if (message.thinking) {
      lines.push('<details><summary>Thinking</summary>', '', message.thinking, '', '</details>', '');
    }
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${conversation.title.replace(/[^\w\- ]+/g, '').trim().slice(0, 50) || 'chat'}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function applyTheme(theme) {
  const resolved =
    theme === 'system'
      ? window.matchMedia('(prefers-color-scheme: light)').matches
        ? 'light'
        : 'dark'
      : theme === 'light'
        ? 'light'
        : 'dark';
  document.documentElement.dataset.theme = resolved;
  store.settings.theme = theme;
  el.toggleTheme.textContent = resolved === 'dark' ? 'Light' : 'Dark';
  saveStore();
}

function setSidebar(open) {
  document.body.dataset.sidebar = open ? 'open' : 'closed';
  el.scrim.hidden = !(open && window.matchMedia('(max-width: 860px)').matches);
}

let lastMobile = null;

function syncSidebar() {
  const mobile = window.matchMedia('(max-width: 860px)').matches;

  if (!mobile) {
    document.body.dataset.sidebar = 'open';
    el.scrim.hidden = true;
  } else if (lastMobile === false || lastMobile === null) {
    // Entering mobile layout: always start with the drawer closed so it can
    // never surprise-cover the conversation area.
    document.body.dataset.sidebar = 'closed';
    el.scrim.hidden = true;
  } else {
    el.scrim.hidden = document.body.dataset.sidebar !== 'open';
  }

  lastMobile = mobile;
}

function autosize() {
  const max = Math.round(window.innerHeight * 0.45);
  el.input.style.height = 'auto';
  el.input.style.height = `${Math.min(el.input.scrollHeight, max)}px`;
  el.input.style.overflowY = el.input.scrollHeight > max ? 'auto' : 'hidden';
}

/* ------------------------------------------------------------------ events */

el.composer.addEventListener('submit', (event) => {
  event.preventDefault();
  if (isStreaming) return;
  void sendMessage(el.input.value);
});

el.input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    el.composer.requestSubmit();
  }
});

el.input.addEventListener('input', autosize);

el.stop.addEventListener('click', () => {
  if (!isStreaming) return;
  stopStreaming();
  toast('Stopped');
});

el.newChat.addEventListener('click', () => {
  if (isStreaming) stopStreaming();
  const conversation = createConversation();
  conversation.model = el.modelSelect.value || store.settings.model;
  renderConversationList();
  renderMessages();
  el.input.focus();
  if (window.matchMedia('(max-width: 860px)').matches) setSidebar(false);
});

el.convList.addEventListener('click', (event) => {
  const item = event.target.closest('.conv-item');
  if (!item) return;
  if (event.target.closest('.conv-del')) {
    deleteConversation(item.dataset.id);
    return;
  }
  setActiveConversation(item.dataset.id);
});

el.convList.addEventListener('keydown', (event) => {
  const item = event.target.closest('.conv-item');
  if (!item || event.target.closest('.conv-del')) return;
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    setActiveConversation(item.dataset.id);
  }
});

el.modelSelect.addEventListener('change', () => {
  store.settings.model = el.modelSelect.value;
  const conversation = activeConversation();
  if (conversation) conversation.model = el.modelSelect.value;
  syncThinkButton();
  saveStore();
});

el.toggleThink.addEventListener('click', () => {
  store.settings.think = store.settings.think === false;
  syncThinkButton();
  saveStore();
});

el.refreshModels.addEventListener('click', () => void loadModels());

el.systemPrompt.addEventListener('input', () => {
  store.settings.system = el.systemPrompt.value;
  saveStore();
});

el.exportChat.addEventListener('click', exportConversation);

el.toggleTheme.addEventListener('click', () => {
  const current = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
  applyTheme(current === 'light' ? 'dark' : 'light');
});

el.toggleSidebar.addEventListener('click', () => {
  setSidebar(document.body.dataset.sidebar !== 'open');
});

el.closeSidebar.addEventListener('click', () => setSidebar(false));
el.scrim.addEventListener('click', () => setSidebar(false));

el.messages.addEventListener('click', (event) => {
  const target = event.target;

  const copyButton = target.closest('.code-copy');
  if (copyButton) {
    const code = copyButton.closest('pre')?.querySelector('code')?.textContent ?? '';
    void copyText(code);
    return;
  }

  if (target.closest('.act-copy')) {
    const content = target.closest('.msg')?.querySelector('.msg-content')?.innerText ?? '';
    void copyText(content);
    return;
  }

  if (target.closest('.act-retry')) void regenerate();
});

window.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    el.newChat.click();
  }
  if (event.key === 'Escape') {
    if (isStreaming) stopStreaming();
    else if (document.body.dataset.sidebar === 'open' && window.matchMedia('(max-width: 860px)').matches) {
      setSidebar(false);
    }
  }
});

window.addEventListener('resize', () => {
  autosize();
  syncSidebar();
});

/* ------------------------------------------------------------------- init */

function init() {
  loadStore();

  applyTheme(store.settings.theme || 'dark');
  el.systemPrompt.value = store.settings.system || '';

  if (!store.activeId || !store.conversations.some((c) => c.id === store.activeId)) {
    store.activeId = store.conversations[0]?.id ?? null;
  }

  document.body.dataset.sidebar = window.matchMedia('(max-width: 860px)').matches
    ? 'closed'
    : 'open';
  el.scrim.hidden = true;
  lastMobile = window.matchMedia('(max-width: 860px)').matches;

  renderConversationList();
  renderMessages();
  autosize();
  el.input.focus();
  syncThinkButton();

  void loadModels();
}

init();
