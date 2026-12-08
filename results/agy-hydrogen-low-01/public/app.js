(() => {
  'use strict';

  const STORAGE_CHATS = 'ollama_chats_v1';
  const STORAGE_SETTINGS = 'ollama_settings_v1';
  const STORAGE_THEME = 'ollama_theme_v1';

  const DEFAULT_SETTINGS = {
    ollamaUrl: 'http://127.0.0.1:11434',
    systemPrompt: '',
    temperature: 0.7,
    selectedModel: '',
  };

  let chats = loadJson(STORAGE_CHATS, []);
  let settings = { ...DEFAULT_SETTINGS, ...loadJson(STORAGE_SETTINGS, {}) };
  let activeChatId = chats[0]?.id || null;
  let activeAbortController = null;

  // DOM elements
  const sidebar = document.getElementById('sidebar');
  const menuToggleBtn = document.getElementById('menuToggleBtn');
  const newChatBtn = document.getElementById('newChatBtn');
  const chatList = document.getElementById('chatList');
  const statusDot = document.getElementById('statusDot');
  const statusText = document.getElementById('statusText');
  const retryConnBtn = document.getElementById('retryConnBtn');
  const modelSelect = document.getElementById('modelSelect');
  const themeToggleBtn = document.getElementById('themeToggleBtn');
  const settingsBtn = document.getElementById('settingsBtn');
  const settingsDialog = document.getElementById('settingsDialog');
  const settingsForm = document.getElementById('settingsForm');
  const closeSettingsBtn = document.getElementById('closeSettingsBtn');
  const resetSettingsBtn = document.getElementById('resetSettingsBtn');
  const ollamaUrlInput = document.getElementById('ollamaUrlInput');
  const systemPromptInput = document.getElementById('systemPromptInput');
  const temperatureInput = document.getElementById('temperatureInput');
  const temperatureValue = document.getElementById('temperatureValue');
  const chatContainer = document.getElementById('chatContainer');
  const emptyState = document.getElementById('emptyState');
  const messagesEl = document.getElementById('messages');
  const chatForm = document.getElementById('chatForm');
  const promptInput = document.getElementById('promptInput');
  const sendBtn = document.getElementById('sendBtn');
  const stopBtn = document.getElementById('stopBtn');

  function loadJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveChats() {
    localStorage.setItem(STORAGE_CHATS, JSON.stringify(chats));
  }

  function saveSettings() {
    localStorage.setItem(STORAGE_SETTINGS, JSON.stringify(settings));
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem(STORAGE_THEME, theme);
  }

  function initTheme() {
    const saved = localStorage.getItem(STORAGE_THEME) || 'dark';
    applyTheme(saved);
  }

  function apiHeaders() {
    const headers = { 'Content-Type': 'application/json' };
    if (settings.ollamaUrl && settings.ollamaUrl.trim()) {
      headers['X-Ollama-Url'] = settings.ollamaUrl.trim();
    }
    return headers;
  }

  async function loadModels() {
    statusDot.className = 'status-dot';
    statusText.textContent = 'Checking Ollama...';

    try {
      const res = await fetch('/api/tags', { headers: apiHeaders() });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.error || `HTTP ${res.status}`);
      }

      const data = await res.json();
      const models = Array.isArray(data.models) ? data.models : [];

      modelSelect.innerHTML = '';
      if (models.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = 'No models found (run: ollama pull llama3.2)';
        modelSelect.appendChild(opt);
        statusDot.className = 'status-dot online';
        statusText.textContent = 'Connected (0 models)';
        return;
      }

      for (const m of models) {
        const opt = document.createElement('option');
        opt.value = m.name;
        const size = m.details?.parameter_size ? ` (${m.details.parameter_size})` : '';
        opt.textContent = `${m.name}${size}`;
        modelSelect.appendChild(opt);
      }

      if (settings.selectedModel && models.some((m) => m.name === settings.selectedModel)) {
        modelSelect.value = settings.selectedModel;
      } else {
        settings.selectedModel = models[0].name;
        modelSelect.value = settings.selectedModel;
        saveSettings();
      }

      statusDot.className = 'status-dot online';
      statusText.textContent = `Connected (${models.length} model${models.length === 1 ? '' : 's'})`;
    } catch (err) {
      modelSelect.innerHTML = '<option value="">Ollama unreachable</option>';
      statusDot.className = 'status-dot offline';
      statusText.textContent = 'Ollama offline';
      console.error('Failed to load models:', err);
    }
  }

  function getActiveChat() {
    return chats.find((c) => c.id === activeChatId) || null;
  }

  function createChat() {
    const id = typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : String(Date.now()) + '-' + Math.random().toString(36).slice(2, 8);
    const chat = {
      id,
      title: 'New Chat',
      messages: [],
      createdAt: Date.now(),
    };
    chats.unshift(chat);
    activeChatId = id;
    saveChats();
    renderChatList();
    renderMessages();
    return chat;
  }

  function deleteChat(id) {
    chats = chats.filter((c) => c.id !== id);
    if (activeChatId === id) {
      activeChatId = chats[0]?.id || null;
    }
    saveChats();
    renderChatList();
    renderMessages();
  }

  function renderChatList() {
    chatList.innerHTML = '';
    for (const chat of chats) {
      const item = document.createElement('div');
      item.className = 'chat-item' + (chat.id === activeChatId ? ' active' : '');

      const title = document.createElement('span');
      title.className = 'chat-item-title';
      title.textContent = chat.title || 'New Chat';

      const delBtn = document.createElement('button');
      delBtn.className = 'chat-item-delete';
      delBtn.type = 'button';
      delBtn.title = 'Delete chat';
      delBtn.textContent = '✕';
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        deleteChat(chat.id);
      });

      item.appendChild(title);
      item.appendChild(delBtn);
      item.addEventListener('click', () => {
        activeChatId = chat.id;
        renderChatList();
        renderMessages();
        sidebar.classList.remove('open');
      });

      chatList.appendChild(item);
    }
  }

  function escapeHtml(str) {
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function renderInlineMarkdown(text) {
    let out = escapeHtml(text);
    out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
    out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    out = out.replace(/\*([^*]+)\*/g, '<em>$1</em>');
    return out;
  }

  function renderMarkdown(text) {
    const parts = [];
    const fenceRegex = /```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g;
    let lastIndex = 0;
    let match;

    while ((match = fenceRegex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parts.push({ type: 'text', content: text.slice(lastIndex, match.index) });
      }
      parts.push({ type: 'code', lang: match[1] || 'text', content: match[2] });
      lastIndex = fenceRegex.lastIndex;
    }

    if (lastIndex < text.length) {
      parts.push({ type: 'text', content: text.slice(lastIndex) });
    }

    const fragment = document.createDocumentFragment();

    for (const part of parts) {
      if (part.type === 'code') {
        const wrapper = document.createElement('div');
        wrapper.className = 'code-block';

        const header = document.createElement('div');
        header.className = 'code-block-header';

        const langSpan = document.createElement('span');
        langSpan.textContent = part.lang;

        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'msg-action-btn';
        copyBtn.textContent = 'Copy';
        copyBtn.addEventListener('click', () => {
          navigator.clipboard?.writeText(part.content);
          copyBtn.textContent = 'Copied';
          setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
        });

        header.appendChild(langSpan);
        header.appendChild(copyBtn);

        const pre = document.createElement('pre');
        const code = document.createElement('code');
        code.textContent = part.content;
        pre.appendChild(code);

        wrapper.appendChild(header);
        wrapper.appendChild(pre);
        fragment.appendChild(wrapper);
      } else {
        const blocks = part.content.split(/\n{2,}/);
        for (const block of blocks) {
          const trimmed = block.trim();
          if (!trimmed) continue;

          const lines = trimmed.split('\n');
          if (lines.every((l) => /^[-*]\s+/.test(l))) {
            const ul = document.createElement('ul');
            for (const l of lines) {
              const li = document.createElement('li');
              li.innerHTML = renderInlineMarkdown(l.replace(/^[-*]\s+/, ''));
              ul.appendChild(li);
            }
            fragment.appendChild(ul);
          } else {
            const p = document.createElement('p');
            p.innerHTML = lines.map(renderInlineMarkdown).join('<br>');
            fragment.appendChild(p);
          }
        }
      }
    }

    return fragment;
  }

  function createMessageElement(msg, isLastAssistant) {
    const el = document.createElement('article');
    el.className = `message ${msg.role}${msg.error ? ' error' : ''}`;

    const header = document.createElement('div');
    header.className = 'message-header';

    const role = document.createElement('span');
    role.className = 'message-role';
    role.textContent = msg.role === 'user' ? 'You' : (msg.model || 'Assistant');

    const actions = document.createElement('div');
    actions.className = 'message-actions';

    if (msg.role === 'assistant' && msg.content) {
      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'msg-action-btn';
      copyBtn.textContent = 'Copy';
      copyBtn.addEventListener('click', () => {
        navigator.clipboard?.writeText(msg.content);
        copyBtn.textContent = 'Copied';
        setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
      });
      actions.appendChild(copyBtn);

      if (isLastAssistant && !activeAbortController) {
        const regenBtn = document.createElement('button');
        regenBtn.type = 'button';
        regenBtn.className = 'msg-action-btn';
        regenBtn.textContent = 'Regenerate';
        regenBtn.addEventListener('click', regenerateLast);
        actions.appendChild(regenBtn);
      }
    }

    header.appendChild(role);
    header.appendChild(actions);

    const content = document.createElement('div');
    content.className = 'message-content';
    if (msg.role === 'user') {
      content.textContent = msg.content;
    } else {
      content.appendChild(renderMarkdown(msg.content || ''));
    }

    el.appendChild(header);
    el.appendChild(content);
    return el;
  }

  function renderMessages() {
    const chat = getActiveChat();
    messagesEl.innerHTML = '';

    if (!chat || chat.messages.length === 0) {
      emptyState.classList.remove('hidden');
      return;
    }

    emptyState.classList.add('hidden');
    const lastIdx = chat.messages.length - 1;
    chat.messages.forEach((msg, idx) => {
      const isLastAssistant = idx === lastIdx && msg.role === 'assistant';
      messagesEl.appendChild(createMessageElement(msg, isLastAssistant));
    });

    chatContainer.scrollTop = chatContainer.scrollHeight;
  }

  function setStreamingState(streaming) {
    sendBtn.classList.toggle('hidden', streaming);
    stopBtn.classList.toggle('hidden', !streaming);
    promptInput.disabled = streaming;
  }

  async function sendMessage(text) {
    const trimmed = text.trim();
    if (!trimmed || activeAbortController) return;

    const model = modelSelect.value;
    if (!model) {
      alert('Please select an Ollama model first (or ensure Ollama is running).');
      return;
    }

    let chat = getActiveChat();
    if (!chat) {
      chat = createChat();
    }

    if (chat.messages.length === 0) {
      chat.title = trimmed.slice(0, 42) + (trimmed.length > 42 ? '…' : '');
    }

    chat.messages.push({ role: 'user', content: trimmed });
    const assistantMsg = { role: 'assistant', content: '', model };
    chat.messages.push(assistantMsg);
    saveChats();
    renderChatList();
    renderMessages();

    await streamAssistantResponse(chat, assistantMsg, model);
  }

  async function regenerateLast() {
    const chat = getActiveChat();
    if (!chat || activeAbortController) return;

    const model = modelSelect.value;
    if (!model) return;

    if (chat.messages[chat.messages.length - 1]?.role === 'assistant') {
      chat.messages.pop();
    }

    const assistantMsg = { role: 'assistant', content: '', model };
    chat.messages.push(assistantMsg);
    saveChats();
    renderMessages();

    await streamAssistantResponse(chat, assistantMsg, model);
  }

  async function streamAssistantResponse(chat, assistantMsg, model) {
    activeAbortController = new AbortController();
    setStreamingState(true);

    const payloadMessages = [];
    if (settings.systemPrompt && settings.systemPrompt.trim()) {
      payloadMessages.push({ role: 'system', content: settings.systemPrompt.trim() });
    }
    for (const m of chat.messages.slice(0, -1)) {
      if (!m.error) {
        payloadMessages.push({ role: m.role, content: m.content });
      }
    }

    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: apiHeaders(),
        signal: activeAbortController.signal,
        body: JSON.stringify({
          model,
          messages: payloadMessages,
          stream: true,
          options: {
            temperature: Number(settings.temperature ?? 0.7),
          },
        }),
      });

      if (!res.ok || !res.body) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.error || `HTTP ${res.status}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          const clean = line.trim();
          if (!clean) continue;
          const chunk = JSON.parse(clean);
          if (chunk.error) {
            throw new Error(chunk.error);
          }
          if (chunk.message?.content) {
            assistantMsg.content += chunk.message.content;
            updateLastAssistantBubble(assistantMsg.content);
          }
        }
      }

      if (buffer.trim()) {
        const chunk = JSON.parse(buffer.trim());
        if (chunk.message?.content) {
          assistantMsg.content += chunk.message.content;
        }
      }
    } catch (err) {
      if (err.name === 'AbortError') {
        assistantMsg.content += assistantMsg.content ? '\n\n*[Generation stopped]*' : '*[Generation stopped]*';
      } else {
        assistantMsg.content = `Error: ${err.message}`;
        assistantMsg.error = true;
      }
    } finally {
      activeAbortController = null;
      setStreamingState(false);
      saveChats();
      renderMessages();
      promptInput.focus();
    }
  }

  function updateLastAssistantBubble(content) {
    const lastContentEl = messagesEl.lastElementChild?.querySelector('.message-content');
    if (lastContentEl) {
      lastContentEl.innerHTML = '';
      lastContentEl.appendChild(renderMarkdown(content));
      chatContainer.scrollTop = chatContainer.scrollHeight;
    }
  }

  function autoResizeTextarea() {
    promptInput.style.height = 'auto';
    promptInput.style.height = Math.min(promptInput.scrollHeight, 180) + 'px';
  }

  // Event listeners
  menuToggleBtn.addEventListener('click', () => {
    sidebar.classList.toggle('open');
  });

  newChatBtn.addEventListener('click', () => {
    createChat();
    sidebar.classList.remove('open');
    promptInput.focus();
  });

  retryConnBtn.addEventListener('click', loadModels);

  modelSelect.addEventListener('change', () => {
    settings.selectedModel = modelSelect.value;
    saveSettings();
  });

  themeToggleBtn.addEventListener('click', () => {
    const current = document.documentElement.getAttribute('data-theme') || 'dark';
    applyTheme(current === 'dark' ? 'light' : 'dark');
  });

  settingsBtn.addEventListener('click', () => {
    ollamaUrlInput.value = settings.ollamaUrl;
    systemPromptInput.value = settings.systemPrompt;
    temperatureInput.value = String(settings.temperature);
    temperatureValue.textContent = String(settings.temperature);
    settingsDialog.showModal();
  });

  closeSettingsBtn.addEventListener('click', () => settingsDialog.close());

  temperatureInput.addEventListener('input', () => {
    temperatureValue.textContent = temperatureInput.value;
  });

  resetSettingsBtn.addEventListener('click', () => {
    ollamaUrlInput.value = DEFAULT_SETTINGS.ollamaUrl;
    systemPromptInput.value = DEFAULT_SETTINGS.systemPrompt;
    temperatureInput.value = String(DEFAULT_SETTINGS.temperature);
    temperatureValue.textContent = String(DEFAULT_SETTINGS.temperature);
  });

  settingsForm.addEventListener('submit', () => {
    settings.ollamaUrl = ollamaUrlInput.value.trim() || DEFAULT_SETTINGS.ollamaUrl;
    settings.systemPrompt = systemPromptInput.value;
    settings.temperature = parseFloat(temperatureInput.value);
    saveSettings();
    loadModels();
  });

  chatForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const text = promptInput.value;
    promptInput.value = '';
    autoResizeTextarea();
    sendMessage(text);
  });

  promptInput.addEventListener('input', autoResizeTextarea);

  promptInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      chatForm.requestSubmit();
    }
  });

  stopBtn.addEventListener('click', () => {
    if (activeAbortController) {
      activeAbortController.abort();
    }
  });

  document.querySelectorAll('.suggestion-chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      const prompt = chip.getAttribute('data-prompt') || '';
      sendMessage(prompt);
    });
  });

  // Init
  initTheme();
  renderChatList();
  renderMessages();
  loadModels();
})();
