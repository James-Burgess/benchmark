import {
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
} from 'react';
import { ArrowUp, ImagePlus, Square, X } from 'lucide-react';
import type { ImageAttachment } from '../types';
import { createId } from '../lib/storage';

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  attachments: ImageAttachment[];
  onAttachmentsChange: (attachments: ImageAttachment[]) => void;
  onSend: () => void;
  onStop: () => void;
  isStreaming: boolean;
  disabled: boolean;
  placeholder: string;
}

function fileToAttachment(file: File): Promise<ImageAttachment | null> {
  if (!file.type.startsWith('image/')) return Promise.resolve(null);
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = typeof reader.result === 'string' ? reader.result : '';
      const commaIdx = dataUrl.indexOf(',');
      if (commaIdx === -1) {
        resolve(null);
        return;
      }
      resolve({
        id: createId(),
        name: file.name || 'pasted-image.png',
        mimeType: file.type,
        dataUrl,
        base64: dataUrl.slice(commaIdx + 1),
      });
    };
    reader.onerror = () => resolve(null);
    reader.readAsDataURL(file);
  });
}

export function Composer({
  value,
  onChange,
  attachments,
  onAttachmentsChange,
  onSend,
  onStop,
  isStreaming,
  disabled,
  placeholder,
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  // Auto-resize textarea height cleanly
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [value]);

  const addFiles = async (files: FileList | File[]) => {
    const list = Array.from(files);
    const results = await Promise.all(list.map(fileToAttachment));
    const valid = results.filter((item): item is ImageAttachment => item !== null);
    if (valid.length > 0) {
      onAttachmentsChange([...attachments, ...valid]);
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (!isStreaming && !disabled && (value.trim() || attachments.length > 0)) {
        onSend();
      }
    } else if (e.key === 'Escape' && isStreaming) {
      e.preventDefault();
      onStop();
    }
  };

  const handlePaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const imageFiles: File[] = [];
    for (const item of Array.from(items)) {
      if (item.kind === 'file' && item.type.startsWith('image/')) {
        const file = item.getAsFile();
        if (file) imageFiles.push(file);
      }
    }
    if (imageFiles.length > 0) {
      e.preventDefault();
      void addFiles(imageFiles);
    }
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer?.files?.length) {
      void addFiles(e.dataTransfer.files);
    }
  };

  const canSend = !disabled && (value.trim().length > 0 || attachments.length > 0);

  return (
    <div className="composer-dock">
      <div
        className={`composer-shell ${dragging ? 'dragging' : ''}`}
        onDragOver={(e) => {
          e.preventDefault();
          if (!dragging) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        {attachments.length > 0 && (
          <div className="composer-attachments">
            {attachments.map((img) => (
              <div key={img.id} className="attachment-chip">
                <img src={img.dataUrl} alt={img.name} />
                <button
                  type="button"
                  className="attachment-remove"
                  onClick={() =>
                    onAttachmentsChange(attachments.filter((item) => item.id !== img.id))
                  }
                  aria-label={`Remove ${img.name}`}
                >
                  <X size={11} />
                </button>
              </div>
            ))}
          </div>
        )}

        <textarea
          ref={textareaRef}
          className="composer-textarea"
          rows={1}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder={placeholder}
          aria-label="Message input"
        />

        <div className="composer-bar">
          <div className="composer-bar-left">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              multiple
              hidden
              onChange={(e) => {
                if (e.target.files) {
                  void addFiles(e.target.files);
                  e.target.value = '';
                }
              }}
            />
            <button
              type="button"
              className="icon-btn sm"
              onClick={() => fileInputRef.current?.click()}
              title="Attach image for vision models"
              aria-label="Attach image"
            >
              <ImagePlus size={16} />
            </button>
            <span className="composer-hint">Enter to send, Shift+Enter for newline</span>
          </div>

          <div className="composer-bar-right">
            {isStreaming ? (
              <button type="button" className="btn-stop" onClick={onStop}>
                <Square size={12} fill="currentColor" />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="button"
                className="btn-send"
                onClick={onSend}
                disabled={!canSend}
              >
                <span>Send</span>
                <ArrowUp size={15} />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
