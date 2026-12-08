export type ConnectionMode = 'proxy' | 'direct';

export type ThemePreference = 'system' | 'light' | 'dark';

export type ThinkMode = 'auto' | 'on' | 'off';

export interface OllamaModelDetails {
  parent_model?: string;
  format?: string;
  family?: string;
  families?: string[];
  parameter_size?: string;
  quantization_level?: string;
}

export interface OllamaModel {
  name: string;
  model: string;
  modified_at: string;
  size: number;
  digest: string;
  details?: OllamaModelDetails;
}

export interface OllamaRunningModel {
  name: string;
  model: string;
  size: number;
  size_vram?: number;
  expires_at?: string;
  details?: OllamaModelDetails;
}

export interface GenerationOptions {
  temperature: number;
  topP: number;
  numCtx: number;
  numPredict: number | null;
  repeatPenalty: number;
  thinkMode: ThinkMode;
}

export interface ImageAttachment {
  id: string;
  name: string;
  mimeType: string;
  dataUrl: string;
  base64: string;
}

export interface MessageMetrics {
  promptTokens?: number;
  evalTokens?: number;
  tokensPerSecond?: number;
  totalDurationMs?: number;
  thinkingDurationMs?: number;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  thinking?: string;
  images?: ImageAttachment[];
  createdAt: number;
  model?: string;
  metrics?: MessageMetrics;
  error?: string;
  stopped?: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  model: string;
  systemPrompt: string;
  options: GenerationOptions;
  messages: ChatMessage[];
  createdAt: number;
  updatedAt: number;
}

export interface AppSettings {
  connectionMode: ConnectionMode;
  directUrl: string;
  theme: ThemePreference;
  defaultModel: string;
  defaultSystemPrompt: string;
  defaultOptions: GenerationOptions;
}

export interface ConnectionStatus {
  state: 'checking' | 'connected' | 'error';
  version?: string;
  error?: string;
  hint?: 'cors_or_offline' | 'ollama_offline' | 'http_error';
  latencyMs?: number;
}

export interface PullProgress {
  model: string;
  status: string;
  completed?: number;
  total?: number;
  percent?: number;
  done?: boolean;
  error?: string;
}
