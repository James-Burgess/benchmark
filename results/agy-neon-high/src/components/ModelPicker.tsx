import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Download, RefreshCw, Search } from 'lucide-react';
import type { OllamaModel, OllamaRunningModel } from '../types';
import { formatBytes } from '../lib/ollama';

interface ModelPickerProps {
  models: OllamaModel[];
  running: OllamaRunningModel[];
  selectedModel: string;
  loading: boolean;
  onSelect: (modelName: string) => void;
  onRefresh: () => void;
  onOpenModels: () => void;
}

export function ModelPicker({
  models,
  running,
  selectedModel,
  loading,
  onSelect,
  onRefresh,
  onOpenModels,
}: ModelPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const rootRef = useRef<HTMLDivElement>(null);

  const runningSet = useMemo(() => new Set(running.map((r) => r.name)), [running]);
  const selectedObj = useMemo(
    () => models.find((m) => m.name === selectedModel),
    [models, selectedModel],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return models;
    return models.filter(
      (m) =>
        m.name.toLowerCase().includes(q) ||
        m.details?.family?.toLowerCase().includes(q) ||
        m.details?.parameter_size?.toLowerCase().includes(q),
    );
  }, [models, query]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  return (
    <div className="model-picker" ref={rootRef}>
      <button
        type="button"
        className="model-picker-trigger"
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        {selectedModel && runningSet.has(selectedModel) && (
          <span className="model-vram-dot" title="Loaded in memory" />
        )}
        <span className="model-picker-name">
          {selectedModel || (models.length > 0 ? 'Select a model' : 'No models installed')}
        </span>
        {selectedObj?.details?.parameter_size && (
          <span className="model-meta-pill">{selectedObj.details.parameter_size}</span>
        )}
        <ChevronDown size={14} style={{ flexShrink: 0, color: 'var(--text-muted)' }} />
      </button>

      {open && (
        <div className="model-dropdown" role="listbox">
          <div className="model-dropdown-search">
            <Search size={14} style={{ color: 'var(--text-muted)' }} />
            <input
              type="text"
              placeholder="Filter local models..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              autoFocus
            />
            <button
              type="button"
              className="icon-btn sm"
              onClick={onRefresh}
              disabled={loading}
              title="Refresh model list"
              aria-label="Refresh model list"
            >
              <RefreshCw size={13} />
            </button>
          </div>

          <div className="model-dropdown-list">
            {filtered.length === 0 ? (
              <div className="sidebar-empty">
                {models.length === 0
                  ? 'No local models found. Pull a model from Connection & Models.'
                  : 'No models match your search.'}
              </div>
            ) : (
              filtered.map((m) => {
                const isSelected = m.name === selectedModel;
                const isLoaded = runningSet.has(m.name);
                const subParts = [
                  m.details?.parameter_size,
                  m.details?.quantization_level,
                  formatBytes(m.size),
                ].filter(Boolean);

                return (
                  <button
                    key={m.name}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    className={`model-option ${isSelected ? 'selected' : ''}`}
                    onClick={() => {
                      onSelect(m.name);
                      setOpen(false);
                      setQuery('');
                    }}
                  >
                    <div className="model-option-main">
                      <span className="model-option-name">
                        {isLoaded && <span className="model-vram-dot" title="Loaded in memory" />}
                        <span>{m.name}</span>
                      </span>
                      <span className="model-option-sub">
                        {subParts.join(' · ')}
                        {isLoaded ? ' · loaded' : ''}
                      </span>
                    </div>
                    {isSelected && <Check size={14} style={{ color: 'var(--accent)', flexShrink: 0 }} />}
                  </button>
                );
              })
            )}
          </div>

          <div className="model-dropdown-footer">
            <span className="field-help">{models.length} installed</span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setOpen(false);
                onOpenModels();
              }}
            >
              <Download size={13} />
              Pull / manage
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
