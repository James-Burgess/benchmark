/* ==========================================================================
   Ollama Chat — browser client
   Vanilla ES module. No build step, no dependencies.
   ========================================================================== */

const STORAGE_KEY = 'ollama-chat.v1';

// NOTE: `think` defaults to 'false' on purpose. Reasoning models stream
// their chain-of-thought separately and it consumes the same token budget as
// the answer, so leaving it on can produce an empty reply.
const DEFAULT_SETTINGS = {
  systemPrompt: '',
  think: false, // 'default' | true | false  — see the note above
  temperature: 0.8,
  numCtx: 0,
  numPredict: 0,
  keepAlive: '5m',
  theme: 'dark',
};

/* ------------------------------------------------------------------ */
/* State                                                              */
/* ------------------------------------------------------------------ */

const state = {
  conversations: [],
  activeId: null,
  settings: { ...DEFAULT_SETTINGS },
  models: [],
  model: null,
  streaming: false,
  abort: null,
  pendingImages: [],
  healthy: null,
  ollamaVersion: null,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const el = {
  app: $('#app'),
  sidebar: $('#sidebar'),
  sidebarBackdrop: $('#sidebarBackdrop'),
  openSidebar: $('#openSidebar'),
  closeSidebar: $('#closeSidebar'),
  newChatBtn: $('#newChatBtn'),
  convList: $('#convList'),
  status: $('#status'),
  statusDot: $('#statusDot'),
  statusText: $('#statusText'),
  settingsBtn: $('#settingsBtn'),
  modelSelect: $('#modelSelect'),
  themeBtn: $('#themeBtn'),
  clearBtn: $('#clearBtn'),
  thread: $('#thread'),
  emptyState: $('#emptyState'),
  suggestions: $('#suggestions'),
  jumpBtn: $('#jumpBtn'),
  composer: $('#composer'),
  input: $('#input'),
  sendBtn: $('#sendBtn'),
  attachBtn: $('#attachBtn'),
  fileInput: $('#fileInput'),
  attachments: $('#attachments'),
  hint: $('#hint'),
  toasts: $('#toasts'),
  msgTemplate: $('#msgTemplate'),
  settingsDialog: $('#settingsDialog'),
  settingsForm: $('#settingsForm'),
  setSystem: $('#setSystem'),
  setThink: $('#setThink'),
  setTemp: $('#setTemp'),
  tempOut: $('#tempOut'),
  setCtx: $('#setCtx'),
  setPredict: $('#setPredict'),
  setKeepAlive: $('#setKeepAlive'),
  resetSettings: $('#resetSettings'),
};

/* ------------------------------------------------------------------ */
/* Utilities                                                          */
/* ------------------------------------------------------------------ */

const uid = () =>
  Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

function formatTime(ts) {
  try {
    return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function formatDay(ts) {
  const d = new Date(ts);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  if (sameDay) return 'Today';
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return 'Yesterday';
  const days = Math.floor((now - d) / 86400000);
  if (days < 7) return 'Previous 7 days';
  if (days < 30) return 'Previous 30 days';
  return d.toLocaleDateString([], { month: 'short', year: 'numeric' });
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;top:-1000px;opacity:0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }
}

/* ------------------------------------------------------------------ */
/* Toasts                                                             */
/* ------------------------------------------------------------------ */

const ICONS = {
  info: '<path d="M12 16v-4M12 8h.01"/><circle cx="12" cy="12" r="9"/>',
  ok: '<path d="M20 6 9 17l-5-5"/>',
  error: '<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>',
};

function toast(message, kind = 'info', timeout = 6000) {
  const node = document.createElement('div');
  node.className = `toast toast--${kind}`;
  node.innerHTML = `
    <span class="toast__icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[kind] || ICONS.info}</svg></span>
    <span class="toast__msg"></span>`;
  $('.toast__msg', node).textContent = message;

  const remove = () => {
    if (!node.isConnected) return;
    node.classList.add('toast--leaving');
    setTimeout(() => node.remove(), 200);
  };

  node.addEventListener('click', remove);
  el.toasts.appendChild(node);
  if (timeout) setTimeout(remove, timeout);

  while (el.toasts.children.length > 4) el.toasts.firstElementChild.remove();
}

import { markdown, escapeHtml } from './markdown.js';

/* ------------------------------------------------------------------ */
/* Persistence                                                        */
/* ------------------------------------------------------------------ */

const persist = debounce(() => {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        conversations: state.conversations,
        activeId: state.activeId,
        settings: state.settings,
        model: state.model,
      })
    );
  } catch (err) {
    console.warn('Could not persist state', err);
  }
}, 250);

function loadState() {
  let data = null;
  try {
    data = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
  } catch {
    data = null;
  }

  if (data && typeof data === 'object') {
    if (Array.isArray(data.conversations)) {
      state.conversations = data.conversations.filter(
        (c) => c && typeof c === 'object' && Array.isArray(c.messages)
      );
    }
    state.settings = { ...DEFAULT_SETTINGS, ...(data.settings || {}) };
    state.activeId = data.activeId || null;
    state.model = typeof data.model === 'string' ? data.model : null;
  }

  // Accept legacy string values ('true'/'false') as well as real booleans.
  const think = state.settings.think;
  if (think === 'true' || think === true) state.settings.think = true;
  else if (think === 'false' || think === false) state.settings.think = false;
  else state.settings.think = 'default';
}

/* ------------------------------------------------------------------ */
/* Conversations                                                      */
/* ------------------------------------------------------------------ */

function activeConversation() {
  return state.conversations.find((c) => c.id === state.activeId) || null;
}

function createConversation() {
  const conv = {
    id: uid(),
    title: 'New chat',
    model: state.model,
    messages: [],
    createdAt: Date.now(),
    updatedAt: Date.now(),
  };
  state.conversations.unshift(conv);
  state.activeId = conv.id;
  persist();
  return conv;
}

function titleFrom(text) {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return 'New chat';
  return clean.length > 48 ? `${clean.slice(0, 48).trimEnd()}…` : clean;
}

function selectConversation(id) {
  if (state.streaming) stopStreaming();
  state.activeId = id;
  const conv = activeConversation();
  if (conv && conv.model && state.models.some((m) => m.name === conv.model)) {
    state.model = conv.model;
    el.modelSelect.value = conv.model;
  }
  renderConversations();
  renderThread();
  persist();
  closeSidebar();
}

function deleteConversation(id) {
  const idx = state.conversations.findIndex((c) => c.id === id);
  if (idx === -1) return;
  if (state.activeId === id && state.streaming) stopStreaming();
  state.conversations.splice(idx, 1);
  if (state.activeId === id) {
    state.activeId = state.conversations[0]?.id ?? null;
  }
  renderConversations();
  renderThread();
  persist();
}

/* ------------------------------------------------------------------ */
/* Rendering — sidebar                                                */
/* ------------------------------------------------------------------ */

function renderConversations() {
  el.convList.replaceChildren();

  if (!state.conversations.length) {
    const p = document.createElement('p');
    p.className = 'conv-empty';
    p.textContent = 'No conversations yet.';
    el.convList.appendChild(p);
    return;
  }

  const sorted = [...state.conversations].sort((a, b) => b.updatedAt - a.updatedAt);
  let lastGroup = null;

  for (const conv of sorted) {
    const group = formatDay(conv.updatedAt);
    if (group !== lastGroup) {
      const h = document.createElement('div');
      h.className = 'conv-group';
      h.textContent = group;
      el.convList.appendChild(h);
      lastGroup = group;
    }

    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'conv-item';
    row.setAttribute('role', 'listitem');
    if (conv.id === state.activeId) row.setAttribute('aria-current', 'true');
    row.dataset.id = conv.id;

    const title = document.createElement('span');
    title.className = 'conv-item__title';
    title.textContent = conv.title || 'New chat';
    row.appendChild(title);

    const del = document.createElement('span');
    del.className = 'conv-item__del';
    del.setAttribute('role', 'button');
    del.setAttribute('tabindex', '0');
    del.setAttribute('aria-label', `Delete ${conv.title || 'chat'}`);
    del.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>';

    const remove = (e) => {
      e.stopPropagation();
      e.preventDefault();
      deleteConversation(conv.id);
    };
    del.addEventListener('click', remove);
    del.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') remove(e);
    });

    row.appendChild(del);

    row.addEventListener('click', () => selectConversation(conv.id));
    el.convList.appendChild(row);
  }
}

/* ------------------------------------------------------------------ */
/* Rendering — messages                                               */
/* ------------------------------------------------------------------ */

const AVATAR_USER = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="3.6"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/></svg>`;
const AVATAR_BOT = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="7" width="16" height="12" rx="4"/><path d="M12 3v4"/><path d="M9 12.5h.01M15 12.5h.01M9.5 16c1.5 1 3.5 1 5 0"/></svg>`;

function buildMessageEl(msg, index) {
  const node = el.msgTemplate.content.firstElementChild.cloneNode(true);
  node.dataset.index = String(index);
  node.dataset.id = msg.id || '';
  node.classList.add(msg.role === 'user' ? 'msg--user' : 'msg--assistant');
  if (msg.error) node.classList.add('msg--error');
  if (msg.streaming) node.classList.add('msg--streaming');

  const avatar = $('.msg__avatar', node);
  avatar.innerHTML = msg.role === 'user' ? AVATAR_USER : AVATAR_BOT;

  $('.msg__author', node).textContent =
    msg.role === 'user' ? 'You' : (msg.model || state.model || 'Assistant');
  $('.msg__time', node).textContent = formatTime(msg.ts || Date.now());

  const images = $('.msg__images', node);
  if (Array.isArray(msg.images) && msg.images.length) {
    for (const src of msg.images) {
      if (!src) continue;
      const img = document.createElement('img');
      img.src = src;
      img.alt = 'Attached image';
      img.loading = 'lazy';
      img.addEventListener('click', () => openLightbox(src));
      images.appendChild(img);
    }
  }

  const thinking = $('.msg__thinking', node);
  const thinkingBody = $('.msg__thinking-body', node);
  if (msg.thinking) {
    thinking.hidden = false;
    thinkingBody.textContent = msg.thinking;
    thinking.dataset.streaming = String(Boolean(msg.streaming && !msg.content));
  } else {
    thinking.hidden = true;
  }

  const content = $('.msg__content', node);
  if (msg.role === 'user') {
    content.textContent = msg.content || '';
    content.style.whiteSpace = 'pre-wrap';
  } else if (msg.streaming && !msg.content) {
    content.innerHTML =
      '<span class="typing" aria-label="Thinking"><span></span><span></span><span></span></span>';
  } else if (msg.notice) {
    content.classList.add('msg__notice');
    content.textContent = msg.notice;
  } else if (msg.error) {
    content.textContent = msg.content || 'Something went wrong.';
  } else {
    content.innerHTML = markdown(msg.content || '');
  }

  content.classList.toggle('is-streaming', Boolean(msg.streaming));
  content.classList.toggle('has-caret', Boolean(msg.streaming && msg.content));

  if (msg.stats) {
    const meta = $('.msg__meta', node);
    const stats = document.createElement('span');
    stats.className = 'msg__time';
    stats.textContent = `· ${msg.stats}`;
    meta.appendChild(stats);
  }

  // Hide actions that don't apply
  const regenBtn = $('[data-action="regenerate"]', node);
  if (msg.role !== 'assistant') regenBtn.remove();
  if (msg.streaming) {
    const actions = $('.msg__actions', node);
    actions.querySelectorAll('button').forEach((b) => b.setAttribute('disabled', ''));
  }

  return node;
}

function updateAssistantEl(node, msg) {
  const content = $('.msg__content', node);
  const thinking = $('.msg__thinking', node);
  const thinkingBody = $('.msg__thinking-body', node);

  if (msg.thinking) {
    thinking.hidden = false;
    if (thinkingBody.textContent !== msg.thinking) {
      const atBottom =
        thinkingBody.scrollHeight - thinkingBody.scrollTop - thinkingBody.clientHeight < 40;
      thinkingBody.textContent = msg.thinking;
      if (atBottom) thinkingBody.scrollTop = thinkingBody.scrollHeight;
    }
    thinking.dataset.streaming = String(Boolean(msg.streaming && !msg.content));
  }

  if (msg.notice) {
    content.classList.add('msg__notice');
    content.classList.remove('has-caret', 'is-streaming');
    if (content.textContent !== msg.notice) content.textContent = msg.notice;
    return;
  }

  if (msg.error) {
    node.classList.add('msg--error');
    content.classList.remove('has-caret');
    content.textContent = msg.content || 'Something went wrong.';
    return;
  }

  if (msg.streaming && !msg.content) {
    content.classList.remove('has-caret');
    if (!content.querySelector('.typing')) {
      content.innerHTML =
        '<span class="typing" aria-label="Thinking"><span></span><span></span><span></span></span>';
    }
    return;
  }

  if (!msg.content) return;

  content.innerHTML = markdown(msg.content);
  content.classList.toggle('has-caret', Boolean(msg.streaming));
}

function renderThread() {
  const conv = activeConversation();
  el.thread.replaceChildren();

  if (!conv || !conv.messages.length) {
    const empty = el.emptyState;
    empty.hidden = false;
    el.thread.appendChild(empty);
    updateComposerState();
    return;
  }

  const frag = document.createDocumentFragment();
  conv.messages.forEach((msg, i) => frag.appendChild(buildMessageEl(msg, i)));
  el.thread.appendChild(frag);
  updateComposerState();
  scrollToBottom(true);
}

/* ------------------------------------------------------------------ */
/* Scrolling                                                          */
/* ------------------------------------------------------------------ */

function isNearBottom(slack = 120) {
  const t = el.thread;
  return t.scrollHeight - t.scrollTop - t.clientHeight < slack;
}

function scrollToBottom(force = false) {
  if (force || isNearBottom()) {
    el.thread.scrollTop = el.thread.scrollHeight;
    el.jumpBtn.hidden = true;
  }
}

function updateJumpButton() {
  el.jumpBtn.hidden = isNearBottom(160) || !el.thread.querySelector('.msg');
}

/* ------------------------------------------------------------------ */
/* Composer                                                           */
/* ------------------------------------------------------------------ */

function autoGrow() {
  const ta = el.input;
  ta.style.height = 'auto';
  ta.style.height = `${Math.min(ta.scrollHeight, 220)}px`;
}

function updateComposerState() {
  const hasModel = Boolean(state.model);
  el.sendBtn.disabled = !state.streaming && (!hasModel || !el.input.value.trim() && !state.pendingImages.length);
  el.sendBtn.classList.toggle('is-streaming', state.streaming);
  el.sendBtn.setAttribute('aria-label', state.streaming ? 'Stop generating' : 'Send message');
  el.input.disabled = !hasModel;
  el.attachBtn.disabled = !hasModel || state.streaming;
  el.modelSelect.disabled = state.models.length === 0;
}

function renderAttachments() {
  el.attachments.replaceChildren();
  el.attachments.hidden = state.pendingImages.length === 0;

  state.pendingImages.forEach((src, idx) => {
    const wrap = document.createElement('div');
    wrap.className = 'attachment';

    const img = document.createElement('img');
    img.src = src;
    img.alt = `Attachment ${idx + 1}`;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'attachment__remove';
    btn.setAttribute('aria-label', 'Remove attachment');
    btn.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>';
    btn.addEventListener('click', () => {
      state.pendingImages.splice(idx, 1);
      renderAttachments();
      updateComposerState();
    });

    wrap.append(img, btn);
    el.attachments.appendChild(wrap);
  });
}

function addImageFile(file) {
  if (!file || !file.type.startsWith('image/')) {
    toast('Only image files are supported.', 'error');
    return;
  }
  if (file.size > 8 * 1024 * 1024) {
    toast('Image is larger than 8 MB.', 'error');
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    state.pendingImages.push(String(reader.result));
    renderAttachments();
    updateComposerState();
  };
  reader.onerror = () => toast('Could not read that image.', 'error');
  reader.readAsDataURL(file);
}

/* ------------------------------------------------------------------ */
/* Chat                                                               */
/* ------------------------------------------------------------------ */

let renderQueued = false;
let lastRender = 0;

function scheduleStreamRender(msg, node) {
  if (renderQueued) return;
  renderQueued = true;
  const run = () => {
    renderQueued = false;
    lastRender = performance.now();
    updateAssistantEl(node, msg);
    if (isNearBottom()) scrollToBottom(true);
    updateJumpButton();
  };
  const wait = Math.max(0, 60 - (performance.now() - lastRender));
  setTimeout(run, wait);
}

function buildPayloadMessages(conv) {
  const messages = conv.messages
    .filter((m) => !m.error && (m.role === 'user' || m.role === 'assistant'))
    .map((m) => {
      const out = { role: m.role, content: m.content || '' };
      if (Array.isArray(m.images) && m.images.length) {
        out.images = m.images
          .map((d) => String(d).replace(/^data:[^;]+;base64,/, ''))
          .filter(Boolean);
      }
      return out;
    })
    .filter((m) => m.content.trim() || (m.images && m.images.length));

  if (state.settings.systemPrompt.trim()) {
    messages.unshift({ role: 'system', content: state.settings.systemPrompt.trim() });
  }
  return messages;
}

async function runAssistant(conv) {
  const assistant = {
    id: uid(),
    role: 'assistant',
    content: '',
    thinking: '',
    model: state.model,
    ts: Date.now(),
    streaming: true,
  };
  conv.messages.push(assistant);

  renderThread();
  const node = el.thread.querySelector(`.msg[data-id="${assistant.id}"]`);
  state.streaming = true;
  updateComposerState();
  setStatus('busy', `${state.model} is responding…`);

  const controller = new AbortController();
  state.abort = controller;

  let startedAt = performance.now();
  let firstTokenAt = 0;

  try {
    const payload = {
      model: state.model,
      messages: buildPayloadMessages(conv),
      stream: true,
    };
    if (state.settings.think === true) payload.think = true;
    else if (state.settings.think === false) payload.think = false;

    const options = {};
    if (Number.isFinite(state.settings.temperature)) options.temperature = state.settings.temperature;
    if (state.settings.numCtx > 0) options.num_ctx = Number(state.settings.numCtx);
    if (state.settings.numPredict > 0) options.num_predict = Number(state.settings.numPredict);
    if (Object.keys(options).length) payload.options = options;
    if (state.settings.keepAlive) payload.keep_alive = state.settings.keepAlive;

    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });

    if (!res.ok) {
      let message = `Request failed (${res.status})`;
      try {
        const err = await res.json();
        if (err && err.error) message = err.error;
      } catch {
        /* ignore */
      }
      throw new Error(message);
    }

    if (!res.body) throw new Error('This browser does not support streaming responses.');

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;

        let json;
        try {
          json = JSON.parse(trimmed);
        } catch {
          continue; // ignore malformed partial line
        }

        if (json.error) throw new Error(json.error);

        const piece = json.message || {};
        if (piece.thinking) assistant.thinking += piece.thinking;
        if (piece.content) {
          if (!firstTokenAt) firstTokenAt = performance.now();
          assistant.content += piece.content;
        }

        if (json.done) {
          const evalCount = Number(json.eval_count) || 0;
          const evalDur = Number(json.eval_duration) || 0;
          if (evalCount && evalDur) {
            const tps = evalCount / (evalDur / 1e9);
            assistant.stats = `${evalCount} tok · ${tps.toFixed(1)} tok/s`;
          } else if (evalCount) {
            assistant.stats = `${evalCount} tok`;
          }
        }

        if (node) scheduleStreamRender(assistant, node);
      }
    }

    if (!assistant.content.trim()) {
      if (assistant.thinking.trim()) {
        // The model spent its whole budget reasoning and never produced an answer.
        assistant.notice =
          'The model used its entire token budget on reasoning and returned no answer. ' +
          'Raise “Max tokens” in Settings, or set “Thinking mode” to “Answer only”.';
      } else {
        assistant.notice = 'The model returned an empty response. Try again, or pick another model.';
      }
    }
  } catch (err) {
    if (err.name === 'AbortError') {
      // Keep the turn visible: a vanished message is confusing.
      if (assistant.content.trim()) {
        assistant.content += '\n\n*— stopped —*';
      } else if (assistant.thinking.trim()) {
        assistant.notice =
          'Stopped before the model produced an answer. Its reasoning is shown above.';
      } else {
        assistant.notice = 'Stopped before the model produced any output.';
      }
    } else {
      const message = err && err.message ? err.message : 'Unexpected error';
      assistant.error = true;
      assistant.content = message;
      toast(message, 'error', 9000);
    }
  } finally {
    assistant.streaming = false;
    state.streaming = false;
    state.abort = null;

    const elapsed = (performance.now() - startedAt) / 1000;
    if (!assistant.stats && assistant.content && elapsed > 0.5) {
      const approx = Math.max(1, Math.round(assistant.content.split(/\s+/).length * 1.33));
      assistant.stats = `${approx} tok · ${(approx / elapsed).toFixed(1)} tok/s`;
    }

    conv.updatedAt = Date.now();
    conv.model = state.model;
    renderThread();
    updateComposerState();
    setStatus(state.healthy === false ? 'error' : 'ok', statusLabel());
    persist();
    el.input.focus();
  }
}

async function sendMessage(text) {
  if (state.streaming) return;

  const content = text.trim();
  if (!content && !state.pendingImages.length) return;
  if (!state.model) {
    toast('No model selected. Is Ollama running?', 'error');
    return;
  }

  let conv = activeConversation();
  if (!conv) conv = createConversation();

  const images = state.pendingImages.slice();
  state.pendingImages = [];
  renderAttachments();

  const userMsg = {
    id: uid(),
    role: 'user',
    content,
    images,
    ts: Date.now(),
  };
  conv.messages.push(userMsg);
  if (!conv.title || conv.title === 'New chat') conv.title = titleFrom(content || 'Image');
  conv.updatedAt = Date.now();
  conv.model = state.model;

  el.input.value = '';
  autoGrow();
  updateComposerState();
  renderConversations();

  await runAssistant(conv);
}

function stopStreaming() {
  if (state.abort) {
    try {
      state.abort.abort();
    } catch {
      /* ignore */
    }
  }
}

async function regenerate(index) {
  if (state.streaming) return;
  const conv = activeConversation();
  if (!conv) return;

  // Drop the assistant message (and anything after it) and re-run.
  conv.messages = conv.messages.slice(0, index);
  while (conv.messages.length && conv.messages[conv.messages.length - 1].role === 'assistant') {
    conv.messages.pop();
  }
  if (!conv.messages.length || conv.messages[conv.messages.length - 1].role !== 'user') {
    conv.messages = conv.messages.slice(0, index);
  }
  if (!conv.messages.some((m) => m.role === 'user')) {
    renderThread();
    return;
  }

  conv.updatedAt = Date.now();
  renderThread();
  await runAssistant(conv);
}

function deleteMessage(index) {
  const conv = activeConversation();
  if (!conv || state.streaming) return;
  const msg = conv.messages[index];
  if (!msg) return;

  conv.messages.splice(index, 1);
  conv.updatedAt = Date.now();
  renderThread();
  renderConversations();
  persist();
}

/* ------------------------------------------------------------------ */
/* Status                                                             */
/* ------------------------------------------------------------------ */

function statusLabel() {
  if (state.streaming) return `${state.model} is responding…`;
  if (state.healthy === null) return 'Checking Ollama…';
  if (state.healthy === false) return 'Ollama unreachable';
  const n = state.models.length;
  const v = state.ollamaVersion ? ` v${state.ollamaVersion}` : '';
  return `Connected${v} · ${n} model${n === 1 ? '' : 's'}`;
}

function setStatus(kind, text) {
  el.status.classList.toggle('status--ok', kind === 'ok');
  el.status.classList.toggle('status--busy', kind === 'busy');
  el.status.classList.toggle('status--error', kind === 'error');
  el.statusText.textContent = text;
}

/* ------------------------------------------------------------------ */
/* API                                                                */
/* ------------------------------------------------------------------ */

async function refreshHealth() {
  try {
    const res = await fetch('/api/health', { cache: 'no-store' });
    const data = await res.json();
    state.healthy = Boolean(data.ok);
    state.ollamaVersion = data.version || null;
  } catch {
    state.healthy = false;
    state.ollamaVersion = null;
  }
  if (!state.streaming) {
    setStatus(state.healthy ? 'ok' : 'error', statusLabel());
  }
  return state.healthy;
}

async function loadModels() {
  try {
    const res = await fetch('/api/models', { cache: 'no-store' });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    state.models = Array.isArray(data.models)
      ? data.models.map((m) => ({
          name: m.name || m.model,
          size: m.size,
          family: m.details?.family,
          params: m.details?.parameter_size,
          capabilities: m.capabilities || [],
        }))
      : [];
    renderModelOptions();
    return true;
  } catch (err) {
    state.models = [];
    renderModelOptions();
    toast(`Could not load models: ${err.message}`, 'error', 9000);
    return false;
  }
}

function renderModelOptions() {
  el.modelSelect.replaceChildren();

  if (!state.models.length) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = state.healthy === false ? 'Ollama offline' : 'No models installed';
    el.modelSelect.appendChild(opt);
    el.modelSelect.disabled = true;
    state.model = null;
    updateComposerState();
    return;
  }

  for (const m of state.models) {
    const opt = document.createElement('option');
    opt.value = m.name;
    const bits = [];
    if (m.params) bits.push(m.params);
    if (m.size) bits.push(`${(m.size / 1e9).toFixed(1)} GB`);
    opt.textContent = bits.length ? `${m.name} · ${bits.join(' · ')}` : m.name;
    el.modelSelect.appendChild(opt);
  }

  const conv = activeConversation();
  const preferred =
    (conv && conv.model && state.models.some((m) => m.name === conv.model) && conv.model) ||
    (state.model && state.models.some((m) => m.name === state.model) && state.model) ||
    state.models[0].name;

  state.model = preferred;
  el.modelSelect.value = preferred;
  el.modelSelect.disabled = false;
  updateComposerState();
}

/* ------------------------------------------------------------------ */
/* Settings                                                           */
/* ------------------------------------------------------------------ */

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme === 'light' ? 'light' : 'dark';
  state.settings.theme = theme === 'light' ? 'light' : 'dark';
  persist();
}

function openSettings() {
  el.setSystem.value = state.settings.systemPrompt || '';
  el.setThink.value = String(state.settings.think);
  el.setTemp.value = String(state.settings.temperature);
  el.tempOut.textContent = Number(state.settings.temperature).toFixed(1);
  el.setCtx.value = String(state.settings.numCtx || 0);
  el.setPredict.value = String(state.settings.numPredict || 0);
  el.setKeepAlive.value = String(state.settings.keepAlive ?? '5m');
  el.settingsDialog.showModal();
}

function saveSettings() {
  state.settings.systemPrompt = el.setSystem.value;
  const think = el.setThink.value;
  state.settings.think = think === 'true' ? true : think === 'false' ? false : 'default';
  state.settings.temperature = Number(el.setTemp.value);
  state.settings.numCtx = Number(el.setCtx.value) || 0;
  state.settings.numPredict = Number(el.setPredict.value) || 0;
  state.settings.keepAlive = el.setKeepAlive.value || '5m';
  persist();
  toast('Settings saved.', 'ok', 2500);
}

/* ------------------------------------------------------------------ */
/* Lightbox                                                           */
/* ------------------------------------------------------------------ */

let lightbox = null;

function openLightbox(src) {
  closeLightbox();
  lightbox = document.createElement('div');
  lightbox.className = 'lightbox';
  const img = document.createElement('img');
  img.src = src;
  img.alt = 'Enlarged image';
  lightbox.appendChild(img);

  const close = () => closeLightbox();
  lightbox.addEventListener('click', close);
  document.addEventListener('keydown', escClose, true);
  document.body.appendChild(lightbox);

  function escClose(e) {
    if (e.key === 'Escape') {
      e.stopPropagation();
      close();
    }
  }
  lightbox._esc = escClose;
}

function closeLightbox() {
  if (!lightbox) return;
  if (lightbox._esc) document.removeEventListener('keydown', lightbox._esc, true);
  lightbox.remove();
  lightbox = null;
}

/* ------------------------------------------------------------------ */
/* Sidebar (mobile)                                                   */
/* ------------------------------------------------------------------ */

function openSidebar() {
  el.app.classList.add('sidebar-open');
  el.sidebarBackdrop.hidden = false;
}

function closeSidebar() {
  el.app.classList.remove('sidebar-open');
  el.sidebarBackdrop.hidden = true;
}

/* ------------------------------------------------------------------ */
/* Events                                                             */
/* ------------------------------------------------------------------ */

function bindEvents() {
  // Composer
  el.input.addEventListener('input', () => {
    autoGrow();
    updateComposerState();
  });

  el.input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      submitComposer();
    }
  });

  el.composer.addEventListener('submit', (e) => {
    e.preventDefault();
    if (state.streaming) {
      stopStreaming();
      return;
    }
    submitComposer();
  });

  el.attachBtn.addEventListener('click', () => el.fileInput.click());

  el.fileInput.addEventListener('change', () => {
    for (const file of el.fileInput.files || []) addImageFile(file);
    el.fileInput.value = '';
  });

  // Paste images
  el.input.addEventListener('paste', (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const item of items) {
      if (item.kind === 'file' && item.type.startsWith('image/')) {
        const file = item.getAsFile();
        if (file) {
          e.preventDefault();
          addImageFile(file);
        }
      }
    }
  });

  // Drag & drop images onto the composer
  el.composer.addEventListener('dragover', (e) => {
    if (e.dataTransfer?.types?.includes('Files')) {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
    }
  });

  el.composer.addEventListener('drop', (e) => {
    const files = e.dataTransfer?.files;
    if (!files || !files.length) return;
    e.preventDefault();
    for (const file of files) addImageFile(file);
  });

  // Suggestions
  el.suggestions.addEventListener('click', (e) => {
    const btn = e.target.closest('.suggestion');
    if (!btn) return;
    const prompt = btn.dataset.prompt || '';
    el.input.value = prompt;
    autoGrow();
    updateComposerState();
    el.input.focus();
    submitComposer();
  });

  // New chat
  el.newChatBtn.addEventListener('click', () => {
    if (state.streaming) stopStreaming();
    const conv = activeConversation();
    if (conv && conv.messages.length === 0) {
      closeSidebar();
      el.input.focus();
      return;
    }
    createConversation();
    renderConversations();
    renderThread();
    closeSidebar();
    el.input.focus();
  });

  // Clear conversation
  el.clearBtn.addEventListener('click', () => {
    const conv = activeConversation();
    if (!conv || !conv.messages.length) {
      toast('Nothing to clear.', 'info', 2000);
      return;
    }
    if (!confirm('Clear every message in this conversation?')) return;
    if (state.streaming) stopStreaming();
    conv.messages = [];
    conv.title = 'New chat';
    conv.updatedAt = Date.now();
    renderThread();
    renderConversations();
    persist();
    toast('Conversation cleared.', 'ok', 2500);
  });

  // Model
  el.modelSelect.addEventListener('change', () => {
    state.model = el.modelSelect.value;
    const conv = activeConversation();
    if (conv) conv.model = state.model;
    persist();
    updateComposerState();
    el.input.focus();
  });

  // Theme
  el.themeBtn.addEventListener('click', () => {
    applyTheme(state.settings.theme === 'dark' ? 'light' : 'dark');
  });

  // Settings
  el.settingsBtn.addEventListener('click', openSettings);
  el.setTemp.addEventListener('input', () => {
    el.tempOut.textContent = Number(el.setTemp.value).toFixed(1);
  });
  el.settingsForm.addEventListener('submit', (e) => {
    const value = e.submitter?.value;
    if (value === 'save') saveSettings();
    // 'close' just dismisses
  });
  el.resetSettings.addEventListener('click', () => {
    el.setSystem.value = DEFAULT_SETTINGS.systemPrompt;
    el.setThink.value = 'default';
    el.setTemp.value = String(DEFAULT_SETTINGS.temperature);
    el.tempOut.textContent = DEFAULT_SETTINGS.temperature.toFixed(1);
    el.setCtx.value = '0';
    el.setPredict.value = '0';
    el.setKeepAlive.value = '5m';
    toast('Defaults restored. Press Save to apply.', 'info', 3000);
  });

  // Mobile sidebar
  el.openSidebar.addEventListener('click', openSidebar);
  el.closeSidebar.addEventListener('click', closeSidebar);
  el.sidebarBackdrop.addEventListener('click', closeSidebar);

  // Thread interactions (delegated)
  el.thread.addEventListener('click', (e) => {
    const copyBtn = e.target.closest('[data-copy-code]');
    if (copyBtn) {
      const code = copyBtn.closest('.code-block')?.querySelector('code')?.textContent ?? '';
      copyText(code).then((ok) => {
        if (!ok) return toast('Could not copy to clipboard.', 'error');
        const label = copyBtn.querySelector('span');
        const prev = label ? label.textContent : '';
        if (label) label.textContent = 'Copied';
        setTimeout(() => {
          if (label) label.textContent = prev || 'Copy';
        }, 1400);
      });
      return;
    }

    const actionBtn = e.target.closest('[data-action]');
    if (actionBtn) {
      const msgEl = actionBtn.closest('.msg');
      const index = Number(msgEl?.dataset.index);
      const conv = activeConversation();
      const msg = conv?.messages[index];
      if (!msg) return;

      const action = actionBtn.dataset.action;
      if (action === 'copy') {
        copyText(msg.content || '').then((ok) => {
          if (ok) toast('Copied to clipboard.', 'ok', 1800);
          else toast('Could not copy to clipboard.', 'error');
        });
      } else if (action === 'regenerate') {
        regenerate(index);
      } else if (action === 'delete') {
        deleteMessage(index);
      }
      return;
    }

    const img = e.target.closest('.msg__images img');
    if (img) openLightbox(img.src);
  });

  // Jump to latest
  el.jumpBtn.addEventListener('click', () => scrollToBottom(true));
  el.thread.addEventListener('scroll', updateJumpButton, { passive: true });

  // Global keys
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && state.streaming) {
      stopStreaming();
      return;
    }
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      el.newChatBtn.click();
    }
    if (e.key === '/' && document.activeElement !== el.input && !isTyping()) {
      e.preventDefault();
      el.input.focus();
    }
  });

  // Re-check Ollama when the tab regains focus
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && !state.streaming) {
      refreshHealth();
    }
  });

  // Keep the layout correct when the viewport resizes
  window.addEventListener('resize', () => {
    if (window.innerWidth > 860) closeSidebar();
  });
}

function isTyping() {
  const a = document.activeElement;
  return (
    a instanceof HTMLInputElement ||
    a instanceof HTMLTextAreaElement ||
    a instanceof HTMLSelectElement ||
    (a instanceof HTMLElement && a.isContentEditable)
  );
}

function submitComposer() {
  if (state.streaming) {
    stopStreaming();
    return;
  }
  const text = el.input.value;
  if (!text.trim() && !state.pendingImages.length) return;
  sendMessage(text);
}

/* ------------------------------------------------------------------ */
/* Boot                                                               */
/* ------------------------------------------------------------------ */

async function boot() {
  loadState();
  applyTheme(state.settings.theme);
  bindEvents();
  autoGrow();

  renderConversations();
  renderThread();
  updateComposerState();
  renderAttachments();

  setStatus('busy', 'Checking Ollama…');
  el.hint.innerHTML =
    'Runs entirely on your machine · <kbd>Enter</kbd> to send · <kbd>Shift</kbd>+<kbd>Enter</kbd> for a new line';

  const healthy = await refreshHealth();
  if (healthy) await loadModels();
  else {
    renderModelOptions();
    toast(
      'Cannot reach Ollama. Start it with "ollama serve", then reload this page.',
      'error',
      12000
    );
  }

  setStatus(healthy && state.models.length ? 'ok' : healthy ? 'busy' : 'error', statusLabel());
  updateComposerState();
  el.input.focus();

  // Periodic health check (only when idle)
  setInterval(() => {
    if (state.streaming || document.visibilityState !== 'visible') return;
    const before = state.healthy;
    refreshHealth().then((ok) => {
      if (before !== ok) {
        if (ok) loadModels();
        else {
          state.models = [];
          renderModelOptions();
        }
      }
    });
  }, 30000);
}

boot();
