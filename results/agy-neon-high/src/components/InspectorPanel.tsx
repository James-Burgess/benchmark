import { useMemo, useState } from 'react';
import {
  Check,
  Copy,
  Download,
  FileJson,
  FileText,
  RefreshCw,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-react';
import type {
  AppSettings,
  ConnectionMode,
  ConnectionStatus,
  Conversation,
  GenerationOptions,
  OllamaModel,
  OllamaRunningModel,
  PullProgress,
  ThinkMode,
} from '../types';
import { formatBytes } from '../lib/ollama';
import { DEFAULT_OPTIONS } from '../lib/storage';

export type InspectorTab = 'parameters' | 'connection';

interface InspectorPanelProps {
  tab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  onClose: () => void;
  conversation: Conversation;
  settings: AppSettings;
  connection: ConnectionStatus;
  models: OllamaModel[];
  running: OllamaRunningModel[];
  pullProgress: PullProgress | null;
  onUpdateConversation: (patch: {
    systemPrompt?: string;
    options?: Partial<GenerationOptions>;
    model?: string;
  }) => void;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onTestConnection: (override?: { mode: ConnectionMode; directUrl: string }) => void;
  onPullModel: (name: string) => void;
  onCancelPull: () => void;
  onDeleteModel: (name: string) => Promise<void>;
  onExportMarkdown: () => void;
  onExportJson: () => void;
}

const SYSTEM_PRESETS: Array<{ label: string; prompt: string }> = [
  { label: 'None', prompt: '' },
  {
    label: 'Code partner',
    prompt:
      'You are a pragmatic senior software engineer. Write clean, runnable code, keep explanations concise, and call out edge cases when they matter.',
  },
  {
    label: 'Direct & brief',
    prompt: 'Answer directly and concisely. Skip preamble, filler, and unnecessary caveats.',
  },
  {
    label: 'Technical editor',
    prompt:
      'Edit and critique technical writing for clarity, structure, and precision while preserving the author voice.',
  },
];

const CTX_OPTIONS = [2048, 4096, 8192, 16384, 32768, 65536];

const POPULAR_MODELS = ['llama3.2', 'qwen3:8b', 'gemma3:4b', 'deepseek-r1:8b', 'llava'];

function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // ignore
    }
  };

  return (
    <div className="cmd-row">
      <span>{command}</span>
      <button
        type="button"
        className="icon-btn sm"
        onClick={handleCopy}
        title="Copy command"
        aria-label="Copy command"
      >
        {copied ? <Check size={13} /> : <Copy size={13} />}
      </button>
    </div>
  );
}

export function InspectorPanel({
  tab,
  onTabChange,
  onClose,
  conversation,
  settings,
  connection,
  models,
  running,
  pullProgress,
  onUpdateConversation,
  onUpdateSettings,
  onTestConnection,
  onPullModel,
  onCancelPull,
  onDeleteModel,
  onExportMarkdown,
  onExportJson,
}: InspectorPanelProps) {
  const [urlDraft, setUrlDraft] = useState(settings.directUrl);
  const [pullName, setPullName] = useState('');
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [deletingModel, setDeletingModel] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const runningSet = useMemo(() => new Set(running.map((r) => r.name)), [running]);

  const handleModeSwitch = (mode: ConnectionMode) => {
    onUpdateSettings({ connectionMode: mode });
    onTestConnection({ mode, directUrl: urlDraft });
  };

  const handleApplyDirectUrl = () => {
    const cleaned = urlDraft.trim() || 'http://localhost:11434';
    setUrlDraft(cleaned);
    onUpdateSettings({ directUrl: cleaned, connectionMode: 'direct' });
    onTestConnection({ mode: 'direct', directUrl: cleaned });
  };

  const handleDelete = async (name: string) => {
    setDeletingModel(name);
    setDeleteError(null);
    try {
      await onDeleteModel(name);
      setConfirmDelete(null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : 'Failed to delete model');
    } finally {
      setDeletingModel(null);
    }
  };

  return (
    <aside className="inspector" aria-label="Chat and Ollama settings">
      <div className="inspector-header">
        <div className="segmented" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'parameters'}
            className={tab === 'parameters' ? 'active' : ''}
            onClick={() => onTabChange('parameters')}
          >
            Parameters
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'connection'}
            className={tab === 'connection' ? 'active' : ''}
            onClick={() => onTabChange('connection')}
          >
            Ollama & Models
          </button>
        </div>

        <button
          type="button"
          className="icon-btn sm"
          onClick={onClose}
          title="Close panel"
          aria-label="Close panel"
        >
          <X size={16} />
        </button>
      </div>

      {tab === 'parameters' ? (
        <div className="inspector-body">
          <div className="field-group">
            <div className="field-header">
              <label className="field-label" htmlFor="system-prompt-input">
                System prompt
              </label>
            </div>
            <div className="preset-row">
              {SYSTEM_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  className={`chip-btn ${conversation.systemPrompt === preset.prompt ? 'active' : ''}`}
                  onClick={() => onUpdateConversation({ systemPrompt: preset.prompt })}
                >
                  {preset.label}
                </button>
              ))}
            </div>
            <textarea
              id="system-prompt-input"
              className="textarea"
              placeholder="Optional instructions sent as the system message..."
              value={conversation.systemPrompt}
              onChange={(e) => onUpdateConversation({ systemPrompt: e.target.value })}
            />
          </div>

          <hr className="divider" />

          <div className="field-group">
            <div className="field-header">
              <label className="field-label" htmlFor="temp-range">
                Temperature
              </label>
              <span className="field-value">{conversation.options.temperature.toFixed(2)}</span>
            </div>
            <input
              id="temp-range"
              className="range-input"
              type="range"
              min={0}
              max={2}
              step={0.05}
              value={conversation.options.temperature}
              onChange={(e) =>
                onUpdateConversation({
                  options: { temperature: Number(e.target.value) },
                })
              }
            />
            <p className="field-help">Lower values are deterministic; higher values increase variety.</p>
          </div>

          <div className="field-group">
            <div className="field-header">
              <label className="field-label" htmlFor="topp-range">
                Top P
              </label>
              <span className="field-value">{conversation.options.topP.toFixed(2)}</span>
            </div>
            <input
              id="topp-range"
              className="range-input"
              type="range"
              min={0.1}
              max={1}
              step={0.05}
              value={conversation.options.topP}
              onChange={(e) =>
                onUpdateConversation({
                  options: { topP: Number(e.target.value) },
                })
              }
            />
          </div>

          <div className="field-group">
            <div className="field-header">
              <span className="field-label">Context window (num_ctx)</span>
              <span className="field-value">{conversation.options.numCtx.toLocaleString()}</span>
            </div>
            <div className="preset-row">
              {CTX_OPTIONS.map((ctx) => (
                <button
                  key={ctx}
                  type="button"
                  className={`chip-btn ${conversation.options.numCtx === ctx ? 'active' : ''}`}
                  onClick={() => onUpdateConversation({ options: { numCtx: ctx } })}
                >
                  {ctx / 1024}K
                </button>
              ))}
            </div>
            <p className="field-help">Larger windows consume more RAM/VRAM in Ollama.</p>
          </div>

          <div className="field-group">
            <div className="field-header">
              <label className="field-label" htmlFor="repeat-range">
                Repeat penalty
              </label>
              <span className="field-value">{conversation.options.repeatPenalty.toFixed(2)}</span>
            </div>
            <input
              id="repeat-range"
              className="range-input"
              type="range"
              min={1}
              max={1.5}
              step={0.05}
              value={conversation.options.repeatPenalty}
              onChange={(e) =>
                onUpdateConversation({
                  options: { repeatPenalty: Number(e.target.value) },
                })
              }
            />
          </div>

          <div className="field-group">
            <div className="field-header">
              <label className="field-label" htmlFor="max-tokens-input">
                Max output tokens
              </label>
              <span className="field-value">
                {conversation.options.numPredict ?? 'Unlimited'}
              </span>
            </div>
            <input
              id="max-tokens-input"
              className="input"
              type="number"
              min={1}
              max={131072}
              placeholder="Leave blank for model default"
              value={conversation.options.numPredict ?? ''}
              onChange={(e) => {
                const raw = e.target.value.trim();
                const parsed = raw ? Math.max(1, Number.parseInt(raw, 10)) : null;
                onUpdateConversation({
                  options: { numPredict: Number.isNaN(parsed) ? null : parsed },
                });
              }}
            />
          </div>

          <div className="field-group">
            <div className="field-header">
              <span className="field-label">Thinking mode</span>
            </div>
            <div className="segmented">
              {(['auto', 'on', 'off'] as ThinkMode[]).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  className={conversation.options.thinkMode === mode ? 'active' : ''}
                  onClick={() => onUpdateConversation({ options: { thinkMode: mode } })}
                >
                  {mode[0].toUpperCase() + mode.slice(1)}
                </button>
              ))}
            </div>
            <p className="field-help">
              Auto leaves thinking to the model default. Use On/Off for reasoning models such as Qwen3 or DeepSeek-R1.
            </p>
          </div>

          <hr className="divider" />

          <div className="field-group">
            <span className="field-label">Actions</span>
            <div className="preset-row">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  onUpdateConversation({
                    options: { ...DEFAULT_OPTIONS },
                  })
                }
              >
                <RotateCcw size={13} />
                Reset options
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={onExportMarkdown}
                disabled={conversation.messages.length === 0}
              >
                <FileText size={13} />
                Export .md
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={onExportJson}
                disabled={conversation.messages.length === 0}
              >
                <FileJson size={13} />
                Export .json
              </button>
            </div>
          </div>
        </div>
      ) : (
        <div className="inspector-body">
          <div className="field-group">
            <div className="field-header">
              <span className="field-label">Connection mode</span>
              <span className="row-inline" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                <span className={`status-dot ${connection.state}`} />
                {connection.state === 'connected'
                  ? connection.latencyMs !== undefined
                    ? `${connection.latencyMs} ms`
                    : 'Connected'
                  : connection.state === 'checking'
                    ? 'Checking'
                    : 'Offline'}
              </span>
            </div>

            <div className="segmented">
              <button
                type="button"
                className={settings.connectionMode === 'proxy' ? 'active' : ''}
                onClick={() => handleModeSwitch('proxy')}
              >
                Local proxy
              </button>
              <button
                type="button"
                className={settings.connectionMode === 'direct' ? 'active' : ''}
                onClick={() => handleModeSwitch('direct')}
              >
                Direct URL
              </button>
            </div>

            {settings.connectionMode === 'proxy' ? (
              <p className="field-help">
                Requests route through <code>/api/ollama</code> to <code>http://127.0.0.1:11434</code> (or <code>OLLAMA_HOST</code>) with zero browser CORS configuration.
              </p>
            ) : (
              <div className="field-group" style={{ marginTop: 4 }}>
                <div className="row-inline">
                  <input
                    className="input"
                    type="url"
                    value={urlDraft}
                    onChange={(e) => setUrlDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleApplyDirectUrl();
                    }}
                    placeholder="http://localhost:11434"
                    aria-label="Ollama server URL"
                  />
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={handleApplyDirectUrl}
                  >
                    Connect
                  </button>
                </div>
                <p className="field-help">
                  Direct browser requests require Ollama to allow this origin via <code>OLLAMA_ORIGINS</code>.
                </p>
              </div>
            )}

            <div className="row-inline" style={{ marginTop: 4 }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => onTestConnection()}
                disabled={connection.state === 'checking'}
              >
                <RefreshCw size={13} />
                Test & refresh
              </button>
              {connection.version && (
                <span className="field-value">v{connection.version}</span>
              )}
            </div>
          </div>

          {connection.state === 'error' && (
            <div className="setup-box">
              <div className="setup-box-title">Cannot reach Ollama</div>
              <p>{connection.error}</p>
              <CopyCommand command="ollama serve" />
              {settings.connectionMode === 'direct' && (
                <>
                  <p>If Ollama is already running, start it with CORS enabled for browser access:</p>
                  <CopyCommand command='OLLAMA_ORIGINS="*" ollama serve' />
                </>
              )}
            </div>
          )}

          <hr className="divider" />

          <div className="field-group">
            <span className="field-label">Pull a model</span>
            <div className="row-inline">
              <input
                className="input"
                type="text"
                placeholder="e.g. llama3.2, qwen3:8b"
                value={pullName}
                onChange={(e) => setPullName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && pullName.trim() && !pullProgress) {
                    onPullModel(pullName.trim());
                    setPullName('');
                  }
                }}
                disabled={Boolean(pullProgress) || connection.state !== 'connected'}
                aria-label="Model name to pull"
              />
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!pullName.trim() || Boolean(pullProgress) || connection.state !== 'connected'}
                onClick={() => {
                  onPullModel(pullName.trim());
                  setPullName('');
                }}
              >
                <Download size={13} />
                Pull
              </button>
            </div>

            <div className="preset-row">
              {POPULAR_MODELS.map((tag) => (
                <button
                  key={tag}
                  type="button"
                  className="chip-btn"
                  disabled={Boolean(pullProgress) || connection.state !== 'connected'}
                  onClick={() => setPullName(tag)}
                >
                  {tag}
                </button>
              ))}
            </div>

            {pullProgress && (
              <div className="setup-box" style={{ padding: 12, gap: 8 }}>
                <div className="field-header">
                  <span className="model-list-name">{pullProgress.model}</span>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={onCancelPull}
                  >
                    Cancel
                  </button>
                </div>
                <div className="field-header">
                  <span className="field-help">{pullProgress.status}</span>
                  {typeof pullProgress.percent === 'number' && (
                    <span className="field-value">{pullProgress.percent}%</span>
                  )}
                </div>
                <div className="progress-track">
                  <div
                    className="progress-fill"
                    style={{ width: `${pullProgress.percent ?? 15}%` }}
                  />
                </div>
                {pullProgress.error && (
                  <p className="field-help" style={{ color: 'var(--status-error)' }}>
                    {pullProgress.error}
                  </p>
                )}
              </div>
            )}
          </div>

          <hr className="divider" />

          <div className="field-group">
            <div className="field-header">
              <span className="field-label">Installed models ({models.length})</span>
            </div>

            {deleteError && (
              <p className="field-help" style={{ color: 'var(--status-error)' }}>
                {deleteError}
              </p>
            )}

            {models.length === 0 ? (
              <p className="field-help">
                No models found yet. Pull a model above or run <code>ollama pull llama3.2</code>.
              </p>
            ) : (
              models.map((m) => {
                const isSelected = conversation.model === m.name;
                const isLoaded = runningSet.has(m.name);
                const isConfirming = confirmDelete === m.name;
                const meta = [
                  m.details?.parameter_size,
                  m.details?.quantization_level,
                  formatBytes(m.size),
                  isLoaded ? 'in memory' : null,
                ]
                  .filter(Boolean)
                  .join(' · ');

                return (
                  <div key={m.name} className="model-list-row">
                    <div className="model-list-info">
                      <span className="model-list-name" title={m.name}>
                        {m.name}
                      </span>
                      <span className="model-list-meta">{meta}</span>
                    </div>

                    {isConfirming ? (
                      <div className="row-inline">
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          disabled={deletingModel === m.name}
                          onClick={() => void handleDelete(m.name)}
                        >
                          {deletingModel === m.name ? '...' : 'Delete'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          onClick={() => setConfirmDelete(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <div className="row-inline">
                        <button
                          type="button"
                          className={`btn btn-sm ${isSelected ? 'btn-primary' : ''}`}
                          onClick={() => onUpdateConversation({ model: m.name })}
                        >
                          {isSelected ? 'Active' : 'Use'}
                        </button>
                        <button
                          type="button"
                          className="icon-btn sm danger"
                          title={`Delete ${m.name}`}
                          aria-label={`Delete ${m.name}`}
                          onClick={() => setConfirmDelete(m.name)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
