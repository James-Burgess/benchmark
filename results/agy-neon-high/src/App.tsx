import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  PanelLeft,
  Plug,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react';
import type {
  AppSettings,
  ChatMessage,
  ConnectionMode,
  ConnectionStatus,
  Conversation,
  GenerationOptions,
  ImageAttachment,
  OllamaModel,
  OllamaRunningModel,
  PullProgress,
} from './types';
import {
  OllamaError,
  checkOllamaConnection,
  deleteOllamaModel,
  pullOllamaModel,
  streamOllamaChat,
} from './lib/ollama';
import {
  createConversation,
  createId,
  deriveTitleFromPrompt,
  exportConversationMarkdown,
  loadActiveChatId,
  loadConversations,
  loadSettings,
  saveActiveChatId,
  saveConversations,
  saveSettings,
} from './lib/storage';
import { Sidebar } from './components/Sidebar';
import { ModelPicker } from './components/ModelPicker';
import { MessageItem } from './components/MessageItem';
import { Composer } from './components/Composer';
import { InspectorPanel, type InspectorTab } from './components/InspectorPanel';

const STARTER_PROMPTS = [
  {
    label: 'Explain a system clearly',
    sub: 'Break down how HTTP streaming and NDJSON work under the hood',
    prompt: 'Explain how HTTP streaming with NDJSON works in a browser app, with a short TypeScript example.',
  },
  {
    label: 'Debug a tricky bug',
    sub: 'Walk through a structured checklist for an intermittent race condition',
    prompt: 'Give me a focused debugging checklist for tracking down an intermittent async race condition in React.',
  },
  {
    label: 'Draft concise docs',
    sub: 'Outline a clear README for a local developer tool',
    prompt: 'Write a concise README template for an open-source local CLI tool: install, quickstart, config, troubleshooting.',
  },
  {
    label: 'Compare tradeoffs',
    sub: 'SQLite vs PostgreSQL for a single-node side project',
    prompt: 'Compare SQLite (WAL mode) and PostgreSQL for a single-node web app. Focus on operational tradeoffs.',
  },
];

function downloadFile(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function App() {
  const [settings, setSettings] = useState<AppSettings>(() => loadSettings());

  const [conversations, setConversations] = useState<Conversation[]>(() => {
    const loaded = loadConversations();
    if (loaded.length > 0) return loaded;
    return [createConversation(loadSettings())];
  });

  const [activeId, setActiveId] = useState<string>(() => {
    const saved = loadActiveChatId();
    const loaded = loadConversations();
    if (saved && loaded.some((c) => c.id === saved)) return saved;
    return loaded[0]?.id ?? '';
  });

  // Ensure activeId always points to an existing conversation
  const activeConversation = useMemo(() => {
    return conversations.find((c) => c.id === activeId) ?? conversations[0];
  }, [conversations, activeId]);

  useEffect(() => {
    if (activeConversation && activeConversation.id !== activeId) {
      setActiveId(activeConversation.id);
    }
  }, [activeConversation, activeId]);

  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth > 960 : true,
  );
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('parameters');

  const [connection, setConnection] = useState<ConnectionStatus>({ state: 'checking' });
  const [models, setModels] = useState<OllamaModel[]>([]);
  const [running, setRunning] = useState<OllamaRunningModel[]>([]);

  const [composerValue, setComposerValue] = useState('');
  const [attachments, setAttachments] = useState<ImageAttachment[]>([]);
  const [streamingMsgId, setStreamingMsgId] = useState<string | null>(null);
  const [isThinkingStream, setIsThinkingStream] = useState(false);
  const [pullProgress, setPullProgress] = useState<PullProgress | null>(null);

  const chatAbortRef = useRef<AbortController | null>(null);
  const pullAbortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);

  // Persist state
  useEffect(() => {
    saveSettings(settings);
  }, [settings]);

  useEffect(() => {
    saveConversations(conversations);
  }, [conversations]);

  useEffect(() => {
    if (activeConversation?.id) {
      saveActiveChatId(activeConversation.id);
    }
  }, [activeConversation?.id]);

  // Apply light/dark/system theme
  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const resolved =
        settings.theme === 'system' ? (media.matches ? 'dark' : 'light') : settings.theme;
      document.documentElement.dataset.theme = resolved;
    };
    apply();
    media.addEventListener('change', apply);
    return () => media.removeEventListener('change', apply);
  }, [settings.theme]);

  // Check Ollama connection & load models
  const refreshOllama = useCallback(
    async (override?: { mode: ConnectionMode; directUrl: string }) => {
      const config = override ?? {
        mode: settings.connectionMode,
        directUrl: settings.directUrl,
      };
      setConnection({ state: 'checking' });

      try {
        const result = await checkOllamaConnection(config);
        setModels(result.models);
        setRunning(result.running);
        setConnection({
          state: 'connected',
          version: result.version,
          latencyMs: result.latencyMs,
        });

        // Auto-select a valid model if current chat has none
        if (result.models.length > 0) {
          const names = new Set(result.models.map((m) => m.name));
          setSettings((prev) => {
            if (prev.defaultModel && names.has(prev.defaultModel)) return prev;
            return { ...prev, defaultModel: result.models[0].name };
          });
          setConversations((prev) =>
            prev.map((c) => {
              if (c.model && names.has(c.model)) return c;
              const fallback =
                settings.defaultModel && names.has(settings.defaultModel)
                  ? settings.defaultModel
                  : result.models[0].name;
              return { ...c, model: fallback };
            }),
          );
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const ollamaErr = err instanceof OllamaError ? err : null;
        setConnection({
          state: 'error',
          error: err instanceof Error ? err.message : 'Unable to connect to Ollama.',
          hint: ollamaErr?.hint,
        });
      }
    },
    [settings.connectionMode, settings.directUrl, settings.defaultModel],
  );

  // Initial connection check on mount
  useEffect(() => {
    void refreshOllama();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Track whether user scrolled up during streaming
  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    stickToBottomRef.current = distanceFromBottom < 140;
  };

  useEffect(() => {
    if (stickToBottomRef.current && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [activeConversation.messages]);

  const stopStreaming = useCallback(() => {
    if (chatAbortRef.current) {
      chatAbortRef.current.abort();
      chatAbortRef.current = null;
    }
  }, []);

  const updateConversationById = useCallback(
    (id: string, updater: (conv: Conversation) => Conversation) => {
      setConversations((prev) => prev.map((c) => (c.id === id ? updater(c) : c)));
    },
    [],
  );

  const handleNewChat = useCallback(() => {
    stopStreaming();
    const fallbackModel =
      activeConversation.model || settings.defaultModel || models[0]?.name || '';
    const next = createConversation(settings, fallbackModel);
    setConversations((prev) => [next, ...prev]);
    setActiveId(next.id);
    setComposerValue('');
    setAttachments([]);
    if (window.innerWidth <= 960) setSidebarOpen(false);
  }, [activeConversation.model, models, settings, stopStreaming]);

  // Global shortcut: Ctrl/Cmd + K for new chat
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        handleNewChat();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleNewChat]);

  const runAssistantStream = useCallback(
    async (convId: string, model: string, systemPrompt: string, options: GenerationOptions, history: ChatMessage[]) => {
      stopStreaming();

      const assistantId = createId();
      const placeholder: ChatMessage = {
        id: assistantId,
        role: 'assistant',
        content: '',
        createdAt: Date.now(),
        model,
      };

      updateConversationById(convId, (c) => ({
        ...c,
        messages: [...history, placeholder],
        updatedAt: Date.now(),
      }));

      const controller = new AbortController();
      chatAbortRef.current = controller;
      setStreamingMsgId(assistantId);
      setIsThinkingStream(false);
      stickToBottomRef.current = true;

      try {
        await streamOllamaChat(
          {
            mode: settings.connectionMode,
            directUrl: settings.directUrl,
          },
          {
            model,
            systemPrompt,
            messages: history,
            options,
          },
          {
            onUpdate: ({ content, thinking, isThinking }) => {
              setIsThinkingStream(isThinking);
              updateConversationById(convId, (c) => ({
                ...c,
                messages: c.messages.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content,
                        thinking: thinking || undefined,
                      }
                    : m,
                ),
              }));
            },
            onDone: ({ content, thinking, metrics }) => {
              updateConversationById(convId, (c) => ({
                ...c,
                updatedAt: Date.now(),
                messages: c.messages.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content,
                        thinking: thinking || undefined,
                        metrics,
                      }
                    : m,
                ),
              }));
            },
          },
          controller.signal,
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          updateConversationById(convId, (c) => ({
            ...c,
            messages: c.messages.map((m) =>
              m.id === assistantId ? { ...m, stopped: true } : m,
            ),
          }));
        } else {
          const errorMessage =
            err instanceof Error ? err.message : 'Request to Ollama failed.';
          updateConversationById(convId, (c) => ({
            ...c,
            messages: c.messages.map((m) =>
              m.id === assistantId ? { ...m, error: errorMessage } : m,
            ),
          }));
        }
      } finally {
        if (chatAbortRef.current === controller) {
          chatAbortRef.current = null;
        }
        setStreamingMsgId(null);
        setIsThinkingStream(false);
      }
    },
    [settings.connectionMode, settings.directUrl, stopStreaming, updateConversationById],
  );

  const sendMessage = useCallback(
    (overrideText?: string) => {
      const text = (overrideText ?? composerValue).trim();
      const imgs = overrideText !== undefined ? [] : attachments;
      if (!text && imgs.length === 0) return;

      const model = activeConversation.model || models[0]?.name;
      if (!model) {
        setInspectorTab('connection');
        setInspectorOpen(true);
        return;
      }

      const userMsg: ChatMessage = {
        id: createId(),
        role: 'user',
        content: text,
        images: imgs.length > 0 ? imgs : undefined,
        createdAt: Date.now(),
      };

      const isFirstTurn = activeConversation.messages.length === 0;
      const nextHistory = [...activeConversation.messages, userMsg];

      updateConversationById(activeConversation.id, (c) => ({
        ...c,
        model,
        title: isFirstTurn && text ? deriveTitleFromPrompt(text) : c.title,
        messages: nextHistory,
        updatedAt: Date.now(),
      }));

      if (overrideText === undefined) {
        setComposerValue('');
        setAttachments([]);
      }

      void runAssistantStream(
        activeConversation.id,
        model,
        activeConversation.systemPrompt,
        activeConversation.options,
        nextHistory,
      );
    },
    [
      activeConversation,
      attachments,
      composerValue,
      models,
      runAssistantStream,
      updateConversationById,
    ],
  );

  const handleEditUserMessage = useCallback(
    (messageId: string, newContent: string) => {
      const idx = activeConversation.messages.findIndex((m) => m.id === messageId);
      if (idx === -1) return;

      const model = activeConversation.model || models[0]?.name;
      if (!model) return;

      const updatedMsg: ChatMessage = {
        ...activeConversation.messages[idx],
        content: newContent,
      };
      const truncated = [...activeConversation.messages.slice(0, idx), updatedMsg];

      updateConversationById(activeConversation.id, (c) => ({
        ...c,
        title: idx === 0 ? deriveTitleFromPrompt(newContent) : c.title,
        messages: truncated,
        updatedAt: Date.now(),
      }));

      void runAssistantStream(
        activeConversation.id,
        model,
        activeConversation.systemPrompt,
        activeConversation.options,
        truncated,
      );
    },
    [activeConversation, models, runAssistantStream, updateConversationById],
  );

  const handleRegenerate = useCallback(
    (assistantMessageId: string) => {
      const idx = activeConversation.messages.findIndex((m) => m.id === assistantMessageId);
      if (idx === -1) return;
      const model = activeConversation.model || models[0]?.name;
      if (!model) return;

      const historyBefore = activeConversation.messages.slice(0, idx);
      if (historyBefore.length === 0) return;

      void runAssistantStream(
        activeConversation.id,
        model,
        activeConversation.systemPrompt,
        activeConversation.options,
        historyBefore,
      );
    },
    [activeConversation, models, runAssistantStream],
  );

  const handleDeleteMessage = useCallback(
    (messageId: string) => {
      updateConversationById(activeConversation.id, (c) => ({
        ...c,
        messages: c.messages.filter((m) => m.id !== messageId),
        updatedAt: Date.now(),
      }));
    },
    [activeConversation.id, updateConversationById],
  );

  const handleDeleteChat = useCallback(
    (id: string) => {
      if (id === activeConversation.id) {
        stopStreaming();
      }
      setConversations((prev) => {
        const remaining = prev.filter((c) => c.id !== id);
        if (remaining.length === 0) {
          const fresh = createConversation(settings, models[0]?.name);
          setActiveId(fresh.id);
          return [fresh];
        }
        if (id === activeId) {
          setActiveId(remaining[0].id);
        }
        return remaining;
      });
    },
    [activeConversation.id, activeId, models, settings, stopStreaming],
  );

  const handleSelectModel = useCallback(
    (modelName: string) => {
      updateConversationById(activeConversation.id, (c) => ({
        ...c,
        model: modelName,
      }));
      setSettings((prev) => ({ ...prev, defaultModel: modelName }));
    },
    [activeConversation.id, updateConversationById],
  );

  const handlePullModel = useCallback(
    async (name: string) => {
      if (pullAbortRef.current) pullAbortRef.current.abort();
      const controller = new AbortController();
      pullAbortRef.current = controller;

      setPullProgress({ model: name, status: 'Starting download...', percent: 0 });
      try {
        await pullOllamaModel(
          { mode: settings.connectionMode, directUrl: settings.directUrl },
          name,
          (progress) => setPullProgress(progress),
          controller.signal,
        );
        setPullProgress(null);
        await refreshOllama();
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          setPullProgress(null);
          return;
        }
        setPullProgress({
          model: name,
          status: 'Pull failed',
          error: err instanceof Error ? err.message : 'Download error',
        });
      } finally {
        if (pullAbortRef.current === controller) {
          pullAbortRef.current = null;
        }
      }
    },
    [refreshOllama, settings.connectionMode, settings.directUrl],
  );

  const handleDeleteModel = useCallback(
    async (name: string) => {
      await deleteOllamaModel(
        { mode: settings.connectionMode, directUrl: settings.directUrl },
        name,
      );
      await refreshOllama();
    },
    [refreshOllama, settings.connectionMode, settings.directUrl],
  );

  const cycleTheme = () => {
    setSettings((prev) => ({
      ...prev,
      theme: prev.theme === 'system' ? 'light' : prev.theme === 'light' ? 'dark' : 'system',
    }));
  };

  const openInspector = (tab: InspectorTab) => {
    if (inspectorOpen && inspectorTab === tab) {
      setInspectorOpen(false);
    } else {
      setInspectorTab(tab);
      setInspectorOpen(true);
    }
  };

  const hasModel = Boolean(activeConversation.model || models.length > 0);
  const canChat = connection.state === 'connected' && hasModel;

  return (
    <div className="app-shell">
      {(sidebarOpen || inspectorOpen) && (
        <div
          className="mobile-backdrop"
          onClick={() => {
            setSidebarOpen(false);
            setInspectorOpen(false);
          }}
        />
      )}

      <Sidebar
        open={sidebarOpen}
        conversations={conversations}
        activeId={activeConversation.id}
        connection={connection}
        theme={settings.theme}
        onSelectChat={(id) => {
          stopStreaming();
          setActiveId(id);
          if (window.innerWidth <= 960) setSidebarOpen(false);
        }}
        onNewChat={handleNewChat}
        onRenameChat={(id, title) =>
          updateConversationById(id, (c) => ({ ...c, title }))
        }
        onDeleteChat={handleDeleteChat}
        onOpenConnection={() => {
          setInspectorTab('connection');
          setInspectorOpen(true);
          if (window.innerWidth <= 960) setSidebarOpen(false);
        }}
        onCycleTheme={cycleTheme}
      />

      <main className="workspace">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="icon-btn"
              onClick={() => setSidebarOpen((prev) => !prev)}
              title={sidebarOpen ? 'Hide sidebar' : 'Show sidebar'}
              aria-label={sidebarOpen ? 'Hide sidebar' : 'Show sidebar'}
            >
              <PanelLeft size={17} />
            </button>

            <ModelPicker
              models={models}
              running={running}
              selectedModel={activeConversation.model}
              loading={connection.state === 'checking'}
              onSelect={handleSelectModel}
              onRefresh={() => void refreshOllama()}
              onOpenModels={() => {
                setInspectorTab('connection');
                setInspectorOpen(true);
              }}
            />
          </div>

          <div className="topbar-right">
            <button
              type="button"
              className={`icon-btn ${inspectorOpen && inspectorTab === 'connection' ? 'active' : ''}`}
              onClick={() => openInspector('connection')}
              title="Ollama connection and models"
              aria-label="Ollama connection and models"
            >
              <Plug size={16} />
            </button>
            <button
              type="button"
              className={`icon-btn ${inspectorOpen && inspectorTab === 'parameters' ? 'active' : ''}`}
              onClick={() => openInspector('parameters')}
              title="System prompt and parameters"
              aria-label="System prompt and parameters"
            >
              <SlidersHorizontal size={16} />
            </button>
          </div>
        </header>

        {connection.state === 'error' && activeConversation.messages.length > 0 && (
          <div className="connection-banner error" role="status">
            <div className="connection-banner-left">
              <AlertTriangle size={15} style={{ flexShrink: 0, color: 'var(--status-error)' }} />
              <span>{connection.error}</span>
            </div>
            <div className="connection-banner-actions">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void refreshOllama()}
              >
                <RefreshCw size={12} />
                Retry
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => {
                  setInspectorTab('connection');
                  setInspectorOpen(true);
                }}
              >
                Configure
              </button>
            </div>
          </div>
        )}

        <div className="chat-scroll" ref={scrollRef} onScroll={handleScroll}>
          {activeConversation.messages.length === 0 ? (
            <div className="empty-state">
              <div className="empty-heading">
                <h1>
                  {activeConversation.model
                    ? `Chat with ${activeConversation.model}`
                    : 'Local Ollama chat'}
                </h1>
                <p>
                  {connection.state === 'connected'
                    ? models.length > 0
                      ? 'Everything runs locally against your Ollama server. Pick a prompt below, attach an image for vision models, or type directly.'
                      : 'Ollama is connected, but no models are installed yet. Pull a model from the Ollama panel to start chatting.'
                    : 'Connect to your local Ollama instance to chat with installed models right in the browser.'}
                </p>
              </div>

              {connection.state === 'error' ? (
                <div className="setup-box">
                  <div className="setup-box-title">Quick setup</div>
                  <p>Make sure Ollama is running locally, then click Retry:</p>
                  <div className="cmd-row">
                    <span>ollama serve</span>
                  </div>
                  <p>
                    Need a different host or port? Switch to Direct URL in the Ollama panel and start Ollama with{' '}
                    <code>OLLAMA_ORIGINS="*"</code>.
                  </p>
                  <div className="row-inline">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => void refreshOllama()}
                    >
                      <RefreshCw size={13} />
                      Retry connection
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setInspectorTab('connection');
                        setInspectorOpen(true);
                      }}
                    >
                      Connection settings
                    </button>
                  </div>
                </div>
              ) : models.length === 0 && connection.state === 'connected' ? (
                <div className="setup-box">
                  <div className="setup-box-title">Install your first model</div>
                  <p>Pull a model directly in the Ollama & Models panel or run this in your terminal:</p>
                  <div className="cmd-row">
                    <span>ollama pull llama3.2</span>
                  </div>
                  <div className="row-inline">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => {
                        setInspectorTab('connection');
                        setInspectorOpen(true);
                      }}
                    >
                      Open model manager
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void refreshOllama()}
                    >
                      <RefreshCw size={13} />
                      Refresh models
                    </button>
                  </div>
                </div>
              ) : (
                <div className="starter-list">
                  {STARTER_PROMPTS.map((item) => (
                    <button
                      key={item.label}
                      type="button"
                      className="starter-btn"
                      disabled={!canChat || Boolean(streamingMsgId)}
                      onClick={() => sendMessage(item.prompt)}
                    >
                      <span className="starter-label">{item.label}</span>
                      <span className="starter-sub">{item.sub}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="chat-container">
              {activeConversation.messages.map((msg, idx) => (
                <MessageItem
                  key={msg.id}
                  message={msg}
                  isStreaming={streamingMsgId === msg.id}
                  isThinking={streamingMsgId === msg.id && isThinkingStream}
                  isLast={idx === activeConversation.messages.length - 1}
                  onCopy={(text) => {
                    void navigator.clipboard.writeText(text).catch(() => {});
                  }}
                  onEditUserMessage={handleEditUserMessage}
                  onRegenerate={handleRegenerate}
                  onDelete={handleDeleteMessage}
                />
              ))}
            </div>
          )}
        </div>

        <Composer
          value={composerValue}
          onChange={setComposerValue}
          attachments={attachments}
          onAttachmentsChange={setAttachments}
          onSend={() => sendMessage()}
          onStop={stopStreaming}
          isStreaming={Boolean(streamingMsgId)}
          disabled={!canChat}
          placeholder={
            !canChat
              ? connection.state === 'connected'
                ? 'Pull or select a model to start chatting...'
                : 'Connect to Ollama to start chatting...'
              : `Message ${activeConversation.model}...`
          }
        />
      </main>

      {inspectorOpen && (
        <InspectorPanel
          tab={inspectorTab}
          onTabChange={setInspectorTab}
          onClose={() => setInspectorOpen(false)}
          conversation={activeConversation}
          settings={settings}
          connection={connection}
          models={models}
          running={running}
          pullProgress={pullProgress}
          onUpdateConversation={(patch) => {
            if (patch.model) {
              setSettings((prev) => ({ ...prev, defaultModel: patch.model! }));
            }
            updateConversationById(activeConversation.id, (c) => ({
              ...c,
              model: patch.model ?? c.model,
              systemPrompt: patch.systemPrompt ?? c.systemPrompt,
              options: patch.options ? { ...c.options, ...patch.options } : c.options,
            }));
          }}
          onUpdateSettings={(patch) =>
            setSettings((prev) => ({ ...prev, ...patch }))
          }
          onTestConnection={(override) => void refreshOllama(override)}
          onPullModel={(name) => void handlePullModel(name)}
          onCancelPull={() => {
            pullAbortRef.current?.abort();
            setPullProgress(null);
          }}
          onDeleteModel={handleDeleteModel}
          onExportMarkdown={() => {
            const slug = activeConversation.title
              .toLowerCase()
              .replace(/[^a-z0-9]+/g, '-')
              .replace(/^-|-$/g, '') || 'ollama-chat';
            downloadFile(
              `${slug}.md`,
              exportConversationMarkdown(activeConversation),
              'text/markdown;charset=utf-8',
            );
          }}
          onExportJson={() => {
            const slug = activeConversation.title
              .toLowerCase()
              .replace(/[^a-z0-9]+/g, '-')
              .replace(/^-|-$/g, '') || 'ollama-chat';
            downloadFile(
              `${slug}.json`,
              JSON.stringify(activeConversation, null, 2),
              'application/json;charset=utf-8',
            );
          }}
        />
      )}
    </div>
  );
}
