import React, { useEffect, useState } from 'react';
import { api, errorMessage } from '../../api/client';

export type ComponentType = 'THEORY' | 'PRACTICAL' | 'TUTORIAL' | 'WORKSHOP';

export interface BatchOption {
  id: string;
  name: string;
  batch_type: 'PRACTICAL' | 'LAB' | 'TUTORIAL' | 'WORKSHOP';
}

interface BatchScopeSelectorProps {
  classId: string;
  isOpen: boolean;
  batchId: string;
  componentType: ComponentType;
  onBatchChange: (batchId: string) => void;
  onComponentChange: (componentType: ComponentType) => void;
  compact?: boolean;
}

const mapBatchTypeToComponent = (bt: BatchOption['batch_type']): ComponentType => {
  if (bt === 'TUTORIAL') return 'TUTORIAL';
  if (bt === 'WORKSHOP') return 'WORKSHOP';
  return 'PRACTICAL';
};

/**
 * Reusable batch & component-type selector for Manual, QR, and Face attendance.
 * Uses cancellation guards so switching classes rapidly never displays stale batches.
 */
export const BatchScopeSelector: React.FC<BatchScopeSelectorProps> = ({
  classId,
  isOpen,
  batchId,
  componentType,
  onBatchChange,
  onComponentChange,
  compact = false,
}) => {
  const [batches, setBatches] = useState<BatchOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    if (!isOpen || !classId) {
      setBatches([]);
      setLoading(false);
      setLoadError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    api<{ batches: BatchOption[] }>('GET', `/api/batches?class_id=${encodeURIComponent(classId)}`)
      .then((res) => {
        if (!cancelled) {
          setBatches(res.batches);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setBatches([]);
          setLoadError(errorMessage(err) || 'Failed to load batches.');
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, classId, retryKey]);

  const handleBatchSelect = (nextId: string) => {
    onBatchChange(nextId);
    if (!nextId) {
      onComponentChange('THEORY');
      return;
    }
    const found = batches.find((b) => b.id === nextId);
    if (found) {
      onComponentChange(mapBatchTypeToComponent(found.batch_type));
    }
  };

  return (
    <div style={{ display: 'grid', gridTemplateColumns: batches.length > 0 ? '1fr 1fr' : '1fr', gap: compact ? '0.5rem' : '0.75rem', marginBottom: compact ? '0.5rem' : '0.75rem' }}>
      <div className="form-group" style={{ margin: 0 }}>
        <label className="form-label" style={{ fontSize: compact ? '0.72rem' : undefined }}>Component Type</label>
        <select
          className={`form-select${compact ? ' form-select-sm' : ''}`}
          value={componentType}
          onChange={(e) => onComponentChange(e.target.value as ComponentType)}
        >
          <option value="THEORY">Theory Lecture</option>
          <option value="PRACTICAL">Practical / Lab</option>
          <option value="TUTORIAL">Tutorial</option>
          <option value="WORKSHOP">Workshop</option>
        </select>
      </div>
      {batches.length > 0 && (
        <div className="form-group" style={{ margin: 0 }}>
          <label className="form-label" style={{ fontSize: compact ? '0.72rem' : undefined }}>Batch Scope</label>
          <select
            className={`form-select${compact ? ' form-select-sm' : ''}`}
            value={batchId}
            disabled={loading}
            onChange={(e) => handleBatchSelect(e.target.value)}
          >
            <option value="">Entire Class</option>
            {batches.map((b) => (
              <option key={b.id} value={b.id}>
                Batch {b.name} ({b.batch_type})
              </option>
            ))}
          </select>
        </div>
      )}
      {loadError && (
        <div style={{ gridColumn: '1 / -1', fontSize: '0.75rem', color: 'var(--red-600)', display: 'flex', alignItems: 'center', gap: 8 }}>
          <span>{loadError}</span>
          <button type="button" className="btn btn-ghost btn-xs" onClick={() => setRetryKey((k) => k + 1)}>
            Retry
          </button>
        </div>
      )}
    </div>
  );
};
