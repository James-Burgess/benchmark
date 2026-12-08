import type {
  ChatMessage,
  ConnectionMode,
  GenerationOptions,
  MessageMetrics,
  OllamaModel,
  OllamaRunningModel,
  PullProgress,
} from '../types';

export interface OllamaEndpointConfig {
  mode: ConnectionMode;
  directUrl: string;
}

export function resolveBaseUrl(config: OllamaEndpointConfig): string {
  if (config.mode === 'proxy') {
    return '/api/ollama';
  }
  const trimmed = config.directUrl.trim().replace(/\/+$/, '');
  return trimmed || 'http://localhost:11434';
}

export class OllamaError extends Error {
  hint: 'cors_or_offline' | 'ollama_offline' | 'http_error';
  status?: number;

  constructor(
    message: string,
    hint: 'cors_or_offline' | 'ollama_offline' | 'http_error',
    status?: number,
  ) {
    super(message);
    this.name = 'OllamaError';
    this.hint = hint;
    this.status = status;
  }
}

async function fetchOllama(
  config: OllamaEndpointConfig,
  path: string,
  init?: RequestInit,
): Promise<Response> {
  const url = `${resolveBaseUrl(config)}${path}`;
  let response: Response;

  try {
    response = await fetch(url, init);
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    if (config.mode === 'direct') {
      throw new OllamaError(
        `Could not reach ${resolveBaseUrl(config)}. Check that Ollama is running and allows this browser origin.`,
        'cors_or_offline',
      );
    }
    throw new OllamaError(
      'Local proxy could not reach Ollama at http://127.0.0.1:11434. Start Ollama and retry.',
      'ollama_offline',
    );
  }

  if (!response.ok) {
    let detail = '';
    try {
      const text = await response.text();
      if (text) {
        try {
          const parsed = JSON.parse(text) as { error?: string };
          detail = parsed.error || text;
        } catch {
          detail = text;
        }
      }
    } catch {
      // ignore body read error
    }

    if (config.mode === 'proxy' && (response.status === 502 || response.status === 503 || response.status === 504 || response.status === 500)) {
      if (!detail || detail.includes('ECONNREFUSED') || detail.includes('proxy') || detail.trim().startsWith('<')) {
        throw new OllamaError(
          'Ollama is not responding on http://127.0.0.1:11434. Run "ollama serve" and retry.',
          'ollama_offline',
          response.status,
        );
      }
    }

    throw new OllamaError(
      detail ? `Ollama error (${response.status}): ${detail}` : `HTTP ${response.status} from Ollama`,
      'http_error',
      response.status,
    );
  }

  return response;
}

export async function checkOllamaConnection(
  config: OllamaEndpointConfig,
  signal?: AbortSignal,
): Promise<{
  version?: string;
  models: OllamaModel[];
  running: OllamaRunningModel[];
  latencyMs: number;
}> {
  const start = performance.now();

  const tagsRes = await fetchOllama(config, '/api/tags', { signal });
  const tagsData = (await tagsRes.json()) as { models?: OllamaModel[] };
  const latencyMs = Math.round(performance.now() - start);

  // Version and running models are optional enhancements; tolerate older Ollama builds
  const [versionResult, psResult] = await Promise.allSettled([
    fetchOllama(config, '/api/version', { signal }).then((r) => r.json() as Promise<{ version?: string }>),
    fetchOllama(config, '/api/ps', { signal }).then((r) => r.json() as Promise<{ models?: OllamaRunningModel[] }>),
  ]);

  const version = versionResult.status === 'fulfilled' ? versionResult.value.version : undefined;
  const running = psResult.status === 'fulfilled' ? psResult.value.models ?? [] : [];
  const models = (tagsData.models ?? []).slice().sort((a, b) => a.name.localeCompare(b.name));

  return { version, models, running, latencyMs };
}

interface RawOllamaChatChunk {
  model?: string;
  message?: {
    role?: string;
    content?: string;
    thinking?: string;
  };
  done?: boolean;
  error?: string;
  total_duration?: number;
  prompt_eval_count?: number;
  eval_count?: number;
  eval_duration?: number;
}

/**
 * Separates inline <think>...</think> tags from visible response content
 * while supporting models that stream native `message.thinking`.
 */
export function splitInlineThinkTags(raw: string): { thinking: string; content: string; inThink: boolean } {
  const openTag = '<think>';
  const closeTag = '</think>';

  const openIdx = raw.indexOf(openTag);
  if (openIdx === -1) {
    return { thinking: '', content: raw, inThink: false };
  }

  const before = raw.slice(0, openIdx);
  const afterOpen = raw.slice(openIdx + openTag.length);
  const closeIdx = afterOpen.indexOf(closeTag);

  if (closeIdx === -1) {
    return {
      thinking: afterOpen.trimStart(),
      content: before.trim(),
      inThink: true,
    };
  }

  const thinking = afterOpen.slice(0, closeIdx).trim();
  const afterClose = afterOpen.slice(closeIdx + closeTag.length).replace(/^\s+/, '');
  const content = before.trim() ? `${before.trim()}\n\n${afterClose}` : afterClose;
  return { thinking, content, inThink: false };
}

export interface StreamChatCallbacks {
  onUpdate: (update: { content: string; thinking: string; isThinking: boolean }) => void;
  onDone: (final: { content: string; thinking: string; metrics: MessageMetrics }) => void;
}

export async function streamOllamaChat(
  config: OllamaEndpointConfig,
  params: {
    model: string;
    systemPrompt: string;
    messages: ChatMessage[];
    options: GenerationOptions;
  },
  callbacks: StreamChatCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const payloadMessages: Array<{
    role: 'system' | 'user' | 'assistant';
    content: string;
    images?: string[];
  }> = [];

  if (params.systemPrompt.trim()) {
    payloadMessages.push({
      role: 'system',
      content: params.systemPrompt.trim(),
    });
  }

  for (const msg of params.messages) {
    if (msg.error && !msg.content.trim()) continue;
    const entry: { role: 'user' | 'assistant'; content: string; images?: string[] } = {
      role: msg.role,
      content: msg.content,
    };
    if (msg.role === 'user' && msg.images && msg.images.length > 0) {
      entry.images = msg.images.map((img) => img.base64);
    }
    payloadMessages.push(entry);
  }

  const optionsPayload: Record<string, number> = {
    temperature: params.options.temperature,
    top_p: params.options.topP,
    num_ctx: params.options.numCtx,
    repeat_penalty: params.options.repeatPenalty,
  };
  if (params.options.numPredict !== null && params.options.numPredict > 0) {
    optionsPayload.num_predict = params.options.numPredict;
  }

  const body: Record<string, unknown> = {
    model: params.model,
    messages: payloadMessages,
    stream: true,
    options: optionsPayload,
  };

  if (params.options.thinkMode === 'on') {
    body.think = true;
  } else if (params.options.thinkMode === 'off') {
    body.think = false;
  }

  const response = await fetchOllama(config, '/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.body) {
    throw new OllamaError('Ollama returned an empty response stream.', 'http_error');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  let rawContent = '';
  let nativeThinking = '';
  let thinkingStart: number | null = null;
  let thinkingDurationMs: number | undefined;
  let metrics: MessageMetrics = {};

  const emit = () => {
    if (nativeThinking) {
      const isThinking = rawContent.length === 0;
      callbacks.onUpdate({
        content: rawContent,
        thinking: nativeThinking,
        isThinking,
      });
      return;
    }

    const parsed = splitInlineThinkTags(rawContent);
    if (parsed.thinking && thinkingStart === null) {
      thinkingStart = performance.now();
    }
    if (parsed.thinking && !parsed.inThink && thinkingStart !== null && thinkingDurationMs === undefined) {
      thinkingDurationMs = Math.round(performance.now() - thinkingStart);
    }

    callbacks.onUpdate({
      content: parsed.content,
      thinking: parsed.thinking,
      isThinking: parsed.inThink,
    });
  };

  const processLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed) return;

    let chunk: RawOllamaChatChunk;
    try {
      chunk = JSON.parse(trimmed) as RawOllamaChatChunk;
    } catch {
      return;
    }

    if (chunk.error) {
      throw new OllamaError(chunk.error, 'http_error');
    }

    if (chunk.message?.thinking) {
      if (thinkingStart === null) {
        thinkingStart = performance.now();
      }
      nativeThinking += chunk.message.thinking;
    }

    if (chunk.message?.content) {
      if (nativeThinking && thinkingStart !== null && thinkingDurationMs === undefined) {
        thinkingDurationMs = Math.round(performance.now() - thinkingStart);
      }
      rawContent += chunk.message.content;
    }

    if (chunk.message?.thinking || chunk.message?.content) {
      emit();
    }

    if (chunk.done) {
      if (thinkingStart !== null && thinkingDurationMs === undefined) {
        thinkingDurationMs = Math.round(performance.now() - thinkingStart);
      }
      const evalDurationSec = chunk.eval_duration ? chunk.eval_duration / 1e9 : 0;
      const tokensPerSecond =
        chunk.eval_count && evalDurationSec > 0
          ? Number((chunk.eval_count / evalDurationSec).toFixed(1))
          : undefined;

      metrics = {
        promptTokens: chunk.prompt_eval_count,
        evalTokens: chunk.eval_count,
        tokensPerSecond,
        totalDurationMs: chunk.total_duration ? Math.round(chunk.total_duration / 1e6) : undefined,
        thinkingDurationMs,
      };
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let newlineIndex = buffer.indexOf('\n');
      while (newlineIndex !== -1) {
        const line = buffer.slice(0, newlineIndex);
        buffer = buffer.slice(newlineIndex + 1);
        processLine(line);
        newlineIndex = buffer.indexOf('\n');
      }
    }

    if (buffer.trim()) {
      processLine(buffer);
    }
  } finally {
    reader.releaseLock();
  }

  const finalParsed = nativeThinking
    ? { thinking: nativeThinking, content: rawContent }
    : splitInlineThinkTags(rawContent);

  callbacks.onDone({
    content: finalParsed.content,
    thinking: finalParsed.thinking,
    metrics,
  });
}

export async function pullOllamaModel(
  config: OllamaEndpointConfig,
  modelName: string,
  onProgress: (progress: PullProgress) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetchOllama(config, '/api/pull', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: modelName.trim(), stream: true }),
    signal,
  });

  if (!response.body) {
    throw new OllamaError('Empty response stream while pulling model.', 'http_error');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const handleLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    const data = JSON.parse(trimmed) as {
      status?: string;
      completed?: number;
      total?: number;
      error?: string;
    };
    if (data.error) {
      throw new OllamaError(data.error, 'http_error');
    }
    const percent =
      data.total && data.total > 0 && typeof data.completed === 'number'
        ? Math.min(100, Math.round((data.completed / data.total) * 100))
        : undefined;
    onProgress({
      model: modelName.trim(),
      status: data.status || 'Downloading',
      completed: data.completed,
      total: data.total,
      percent,
      done: data.status === 'success',
    });
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx = buffer.indexOf('\n');
      while (idx !== -1) {
        handleLine(buffer.slice(0, idx));
        buffer = buffer.slice(idx + 1);
        idx = buffer.indexOf('\n');
      }
    }
    if (buffer.trim()) {
      handleLine(buffer);
    }
  } finally {
    reader.releaseLock();
  }
}

export async function deleteOllamaModel(
  config: OllamaEndpointConfig,
  modelName: string,
): Promise<void> {
  await fetchOllama(config, '/api/delete', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: modelName }),
  });
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let idx = 0;
  let value = bytes;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx++;
  }
  return `${value >= 10 || idx === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[idx]}`;
}
