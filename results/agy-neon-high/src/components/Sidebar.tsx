import { useMemo, useState } from 'react';
import {
  Check,
  Monitor,
  Moon,
  Pencil,
  Plus,
  Search,
  Sun,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import type { ConnectionStatus, Conversation, ThemePreference } from '../types';

interface SidebarProps {
  open: boolean;
  conversations: Conversation[];
  activeId: string;
  connection: ConnectionStatus;
  theme: ThemePreference;
  onSelectChat: (id: string) => void;
  onNewChat: () => void;
  onRenameChat: (id: string, title: string) => void;
  onDeleteChat: (id: string) => void;
  onOpenConnection: () => void;
  onCycleTheme: () => void;
}

function getDateBucket(timestamp: number): string {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const dayMs = 86_400_000;

  if (timestamp >= startOfToday) return 'Today';
  if (timestamp >= startOfToday - dayMs) return 'Yesterday';
  if (timestamp >= startOfToday - 7 * dayMs) return 'Previous 7 days';
  return 'Older';
}

export function Sidebar({
  open,
  conversations,
  activeId,
  connection,
  theme,
  onSelectChat,
  onNewChat,
  onRenameChat,
  onDeleteChat,
  onOpenConnection,
  onCycleTheme,
}: SidebarProps) {
  const [search, setSearch] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');

  const grouped = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = q
      ? conversations.filter(
          (c) =>
            c.title.toLowerCase().includes(q) ||
            c.model.toLowerCase().includes(q) ||
            c.messages.some((m) => m.content.toLowerCase().includes(q)),
        )
      : conversations;

    const order = ['Today', 'Yesterday', 'Previous 7 days', 'Older'];
    const map = new Map<string, Conversation[]>();
    for (const label of order) map.set(label, []);

    for (const conv of filtered) {
      const bucket = getDateBucket(conv.updatedAt);
      map.get(bucket)?.push(conv);
    }

    return order
      .map((label) => ({ label, items: map.get(label) ?? [] }))
      .filter((g) => g.items.length > 0);
  }, [conversations, search]);

  const commitRename = () => {
    if (editingId && editTitle.trim()) {
      onRenameChat(editingId, editTitle.trim());
    }
    setEditingId(null);
  };

  const statusText =
    connection.state === 'connected'
      ? connection.version
        ? `Ollama ${connection.version}`
        : 'Ollama connected'
      : connection.state === 'checking'
        ? 'Connecting...'
        : 'Ollama disconnected';

  const ThemeIcon = theme === 'light' ? Sun : theme === 'dark' ? Moon : Monitor;
  const themeLabel =
    theme === 'light' ? 'Light theme' : theme === 'dark' ? 'Dark theme' : 'System theme';

  return (
    <aside className={`sidebar ${open ? '' : 'collapsed'}`} aria-label="Conversations">
      <div className="sidebar-top">
        <div className="brand-row">
          <div className="brand-lockup">
            <div className="brand-mark" aria-hidden="true">
              <Terminal size={13} strokeWidth={2.2} />
            </div>
            <span className="brand-name">Loom</span>
          </div>
          <span className="brand-tag">ollama</span>
        </div>

        <button type="button" className="btn-new-chat" onClick={onNewChat}>
          <span className="btn-new-chat-left">
            <Plus size={15} />
            <span>New chat</span>
          </span>
          <span className="kbd">Ctrl K</span>
        </button>

        <div className="sidebar-search">
          <Search size={13} className="sidebar-search-icon" />
          <input
            type="text"
            placeholder="Search chats..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search conversations"
          />
        </div>
      </div>

      <div className="sidebar-list">
        {grouped.length === 0 ? (
          <div className="sidebar-empty">
            {search ? 'No matching conversations.' : 'Start a chat to build your local history.'}
          </div>
        ) : (
          grouped.map((group) => (
            <div key={group.label} className="chat-group">
              <div className="chat-group-label">{group.label}</div>
              {group.items.map((conv) => {
                const isActive = conv.id === activeId;
                const isEditing = editingId === conv.id;

                return (
                  <div
                    key={conv.id}
                    className={`chat-item ${isActive ? 'active' : ''}`}
                    onClick={() => {
                      if (!isEditing) onSelectChat(conv.id);
                    }}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (!isEditing && (e.key === 'Enter' || e.key === ' ')) {
                        e.preventDefault();
                        onSelectChat(conv.id);
                      }
                    }}
                  >
                    <div className="chat-item-main">
                      {isEditing ? (
                        <input
                          className="chat-item-rename"
                          value={editTitle}
                          onChange={(e) => setEditTitle(e.target.value)}
                          onClick={(e) => e.stopPropagation()}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') commitRename();
                            if (e.key === 'Escape') setEditingId(null);
                          }}
                          onBlur={commitRename}
                          autoFocus
                        />
                      ) : (
                        <>
                          <span className="chat-item-title">{conv.title}</span>
                          {conv.model && <span className="chat-item-meta">{conv.model}</span>}
                        </>
                      )}
                    </div>

                    {!isEditing ? (
                      <div
                        className="chat-item-actions"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          className="icon-btn sm"
                          title="Rename chat"
                          aria-label="Rename chat"
                          onClick={() => {
                            setEditingId(conv.id);
                            setEditTitle(conv.title);
                          }}
                        >
                          <Pencil size={12} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn sm danger"
                          title="Delete chat"
                          aria-label="Delete chat"
                          onClick={() => onDeleteChat(conv.id)}
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    ) : (
                      <div
                        className="row-inline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          className="icon-btn sm"
                          onClick={commitRename}
                          aria-label="Save title"
                        >
                          <Check size={12} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn sm"
                          onClick={() => setEditingId(null)}
                          aria-label="Cancel rename"
                        >
                          <X size={12} />
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>

      <div className="sidebar-footer">
        <button
          type="button"
          className="status-pill"
          onClick={onOpenConnection}
          title="Connection and model settings"
        >
          <span className={`status-dot ${connection.state}`} />
          <span className="status-pill-text">{statusText}</span>
        </button>

        <button
          type="button"
          className="icon-btn"
          onClick={onCycleTheme}
          title={`${themeLabel} (click to switch)`}
          aria-label={themeLabel}
        >
          <ThemeIcon size={16} />
        </button>
      </div>
    </aside>
  );
}
