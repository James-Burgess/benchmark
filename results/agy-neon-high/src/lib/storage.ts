import type { AppSettings, Conversation, GenerationOptions } from '../types';

const SETTINGS_KEY = 'loom_ollama_settings_v1';
const CONVERSATIONS_KEY = 'loom_ollama_conversations_v1';
const ACTIVE_CHAT_KEY = 'loom_ollama_active_chat_v1';

export const DEFAULT_OPTIONS: GenerationOptions = {
  temperature: 0.7,
  topP: 0.9,
  numCtx: 8192,
  numPredict: null,
  repeatPenalty: 1.1,
  thinkMode: 'auto',
};

export const DEFAULT_SETTINGS: AppSettings = {
  connectionMode: 'proxy',
  directUrl: 'http://localhost:11434',
  theme: 'system',
  defaultModel: '',
  defaultSystemPrompt: '',
  defaultOptions: { ...DEFAULT_OPTIONS },
};

export function createId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export function loadSettings(): AppSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS, defaultOptions: { ...DEFAULT_OPTIONS } };
    const parsed = JSON.parse(raw) as Partial<AppSettings>;
    return {
      ...DEFAULT_SETTINGS,
      ...parsed,
      defaultOptions: {
        ...DEFAULT_OPTIONS,
        ...(parsed.defaultOptions ?? {}),
      },
    };
  } catch {
    return { ...DEFAULT_SETTINGS, defaultOptions: { ...DEFAULT_OPTIONS } };
  }
}

export function saveSettings(settings: AppSettings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // Ignore storage quota errors
  }
}

export function loadConversations(): Conversation[] {
  try {
    const raw = localStorage.getItem(CONVERSATIONS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed as Conversation[];
  } catch {
    return [];
  }
}

export function saveConversations(conversations: Conversation[]): void {
  try {
    localStorage.setItem(CONVERSATIONS_KEY, JSON.stringify(conversations));
  } catch {
    // If images fill localStorage, retry without inline image dataUrls for older chats
    try {
      const stripped = conversations.map((c, idx) =>
        idx === 0
          ? c
          : {
              ...c,
              messages: c.messages.map((m) => ({
                ...m,
                images: undefined,
              })),
            },
      );
      localStorage.setItem(CONVERSATIONS_KEY, JSON.stringify(stripped));
    } catch {
      // Ignore if still over quota
    }
  }
}

export function loadActiveChatId(): string | null {
  try {
    return localStorage.getItem(ACTIVE_CHAT_KEY);
  } catch {
    return null;
  }
}

export function saveActiveChatId(id: string | null): void {
  try {
    if (id) {
      localStorage.setItem(ACTIVE_CHAT_KEY, id);
    } else {
      localStorage.removeItem(ACTIVE_CHAT_KEY);
    }
  } catch {
    // Ignore
  }
}

export function createConversation(settings: AppSettings, model?: string): Conversation {
  const now = Date.now();
  return {
    id: createId(),
    title: 'New chat',
    model: model || settings.defaultModel || '',
    systemPrompt: settings.defaultSystemPrompt,
    options: { ...settings.defaultOptions },
    messages: [],
    createdAt: now,
    updatedAt: now,
  };
}

export function deriveTitleFromPrompt(prompt: string): string {
  const cleaned = prompt.replace(/\s+/g, ' ').trim();
  if (!cleaned) return 'New chat';
  return cleaned.length > 48 ? `${cleaned.slice(0, 48).trimEnd()}...` : cleaned;
}

export function exportConversationMarkdown(conv: Conversation): string {
  const lines: string[] = [
    `# ${conv.title}`,
    '',
    `- **Model**: \`${conv.model || 'unset'}\``,
    `- **Exported**: ${new Date().toISOString()}`,
  ];
  if (conv.systemPrompt.trim()) {
    lines.push(`- **System prompt**: ${conv.systemPrompt.trim()}`);
  }
  lines.push('', '---', '');

  for (const msg of conv.messages) {
    lines.push(msg.role === 'user' ? '## User' : `## Assistant (${msg.model || conv.model || 'Ollama'})`);
    lines.push('');
    if (msg.thinking) {
      lines.push('<details><summary>Reasoning</summary>', '', msg.thinking, '', '</details>', '');
    }
    lines.push(msg.content || '(empty)');
    lines.push('');
  }
  return lines.join('\n');
}
