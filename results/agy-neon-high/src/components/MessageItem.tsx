import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Pencil,
  RotateCcw,
  Trash2,
} from 'lucide-react';
import type { ChatMessage } from '../types';
import { MarkdownContent } from './MarkdownContent';

interface MessageItemProps {
  message: ChatMessage;
  isStreaming: boolean;
  isThinking: boolean;
  isLast: boolean;
  onCopy: (text: string) => void;
  onEditUserMessage: (messageId: string, newContent: string) => void;
  onRegenerate: (messageId: string) => void;
  onDelete: (messageId: string) => void;
}

export function MessageItem({
  message,
  isStreaming,
  isThinking,
  isLast,
  onCopy,
  onEditUserMessage,
  onRegenerate,
  onDelete,
}: MessageItemProps) {
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.content);
  const [thinkingOpen, setThinkingOpen] = useState(false);

  // Auto-open reasoning drawer while actively streaming thinking, then collapse once answer begins
  useEffect(() => {
    if (isStreaming && isThinking) {
      setThinkingOpen(true);
    } else if (isStreaming && !isThinking && message.content.length > 0) {
      setThinkingOpen(false);
    }
  }, [isStreaming, isThinking, message.content.length]);

  const handleCopy = () => {
    onCopy(message.content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  const handleSaveEdit = () => {
    const trimmed = draft.trim();
    if (!trimmed) return;
    setEditing(false);
    onEditUserMessage(message.id, trimmed);
  };

  if (message.role === 'user') {
    return (
      <div className={`msg-row user ${isLast ? 'is-last' : ''}`}>
        {editing ? (
          <div className="msg-edit-box">
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                  e.preventDefault();
                  handleSaveEdit();
                } else if (e.key === 'Escape') {
                  setEditing(false);
                  setDraft(message.content);
                }
              }}
              autoFocus
            />
            <div className="msg-edit-actions">
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => {
                  setEditing(false);
                  setDraft(message.content);
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={handleSaveEdit}
                disabled={!draft.trim()}
              >
                Save & resend
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="msg-user-bubble">
              {message.images && message.images.length > 0 && (
                <div className="msg-images">
                  {message.images.map((img) => (
                    <img
                      key={img.id}
                      src={img.dataUrl}
                      alt={img.name}
                      className="msg-image-thumb"
                    />
                  ))}
                </div>
              )}
              {message.content}
            </div>
            <div className="msg-actions">
              <button
                type="button"
                className="icon-btn sm"
                onClick={handleCopy}
                title="Copy message"
                aria-label="Copy message"
              >
                {copied ? <Check size={13} /> : <Copy size={13} />}
              </button>
              <button
                type="button"
                className="icon-btn sm"
                onClick={() => {
                  setDraft(message.content);
                  setEditing(true);
                }}
                disabled={isStreaming}
                title="Edit and resend"
                aria-label="Edit and resend"
              >
                <Pencil size={13} />
              </button>
              <button
                type="button"
                className="icon-btn sm danger"
                onClick={() => onDelete(message.id)}
                disabled={isStreaming}
                title="Delete message"
                aria-label="Delete message"
              >
                <Trash2 size={13} />
              </button>
            </div>
          </>
        )}
      </div>
    );
  }

  const thinkingSeconds =
    message.metrics?.thinkingDurationMs && message.metrics.thinkingDurationMs >= 100
      ? (message.metrics.thinkingDurationMs / 1000).toFixed(1)
      : null;

  return (
    <div className={`msg-row assistant ${isLast ? 'is-last' : ''}`}>
      <div className="msg-assistant-wrap">
        <div className="msg-assistant-header">
          <span className="msg-model-name">{message.model || 'Ollama'}</span>
          {message.stopped && <span>Stopped</span>}
        </div>

        {message.thinking && (
          <div className="thinking-box">
            <button
              type="button"
              className="thinking-toggle"
              onClick={() => setThinkingOpen((prev) => !prev)}
              aria-expanded={thinkingOpen}
            >
              <span className="thinking-toggle-left">
                {thinkingOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span>
                  {isStreaming && isThinking
                    ? 'Thinking...'
                    : thinkingSeconds
                      ? `Thought for ${thinkingSeconds}s`
                      : 'Reasoning'}
                </span>
              </span>
              {isStreaming && isThinking && <span className="typing-dot" />}
            </button>
            {thinkingOpen && <div className="thinking-body">{message.thinking}</div>}
          </div>
        )}

        {message.content ? (
          <MarkdownContent content={message.content} />
        ) : isStreaming && !message.thinking ? (
          <div className="typing-indicator">
            <span className="typing-dot" />
            <span>Generating response...</span>
          </div>
        ) : null}

        {message.error && (
          <div className="msg-error-box" role="alert">
            <div className="row-inline" style={{ alignItems: 'flex-start' }}>
              <AlertCircle size={15} style={{ flexShrink: 0, marginTop: 2 }} />
              <span>{message.error}</span>
            </div>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => onRegenerate(message.id)}
              disabled={isStreaming}
            >
              <RotateCcw size={13} />
              Retry
            </button>
          </div>
        )}

        {!isStreaming && (
          <div className="msg-footer">
            <div className="msg-actions">
              <button
                type="button"
                className="icon-btn sm"
                onClick={handleCopy}
                title="Copy response"
                aria-label="Copy response"
                disabled={!message.content}
              >
                {copied ? <Check size={13} /> : <Copy size={13} />}
              </button>
              <button
                type="button"
                className="icon-btn sm"
                onClick={() => onRegenerate(message.id)}
                title="Regenerate response"
                aria-label="Regenerate response"
              >
                <RotateCcw size={13} />
              </button>
              <button
                type="button"
                className="icon-btn sm danger"
                onClick={() => onDelete(message.id)}
                title="Delete response"
                aria-label="Delete response"
              >
                <Trash2 size={13} />
              </button>
            </div>

            {message.metrics && (message.metrics.tokensPerSecond || message.metrics.evalTokens) && (
              <div className="msg-metrics">
                {message.metrics.tokensPerSecond && (
                  <span>{message.metrics.tokensPerSecond} tok/s</span>
                )}
                {message.metrics.evalTokens && <span>{message.metrics.evalTokens} tokens</span>}
                {message.metrics.totalDurationMs && (
                  <span>{(message.metrics.totalDurationMs / 1000).toFixed(1)}s</span>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
