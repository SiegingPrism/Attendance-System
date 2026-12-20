import React, { useCallback, useEffect, useState } from 'react';
import { BookOpen, Save } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

type ProgressStatus = 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED';

interface SyllabusTopic {
  id: string;
  unit_number: number;
  chapter: string;
  topic: string;
  planned_hours: number;
}

interface ProgressDraft {
  checked: boolean;
  status: ProgressStatus;
  duration_hours: number;
  is_revision: boolean;
  notes: string;
  homework: string;
}

interface SessionProgressPanelProps {
  sessionId: string;
  subjectId: string;
}

/** Optional collapsible lecture progress logger — never blocks attendance finalization. */
export const SessionProgressPanel: React.FC<SessionProgressPanelProps> = ({ sessionId, subjectId }) => {
  const [topics, setTopics] = useState<SyllabusTopic[]>([]);
  const [drafts, setDrafts] = useState<Record<string, ProgressDraft>>({});
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [tRes, pRes] = await Promise.all([
        api<{ topics: SyllabusTopic[] }>('GET', `/api/syllabus/topics?subject_id=${encodeURIComponent(subjectId)}`),
        api<{ entries: Array<{ topic_id: string; status: ProgressStatus; duration_hours: number; is_revision: number; notes: string | null; homework: string | null }> }>('GET', `/api/syllabus/sessions/${encodeURIComponent(sessionId)}/progress`),
      ]);
      setTopics(tRes.topics);
      const next: Record<string, ProgressDraft> = {};
      for (const e of pRes.entries) {
        next[e.topic_id] = {
          checked: true,
          status: e.status,
          duration_hours: e.duration_hours || 1,
          is_revision: Boolean(e.is_revision),
          notes: e.notes || '',
          homework: e.homework || '',
        };
      }
      setDrafts(next);
    } catch {
      // Optional panel; do not interrupt attendance flow
    }
  }, [sessionId, subjectId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (topics.length === 0) return null;

  const updateDraft = (topicId: string, patch: Partial<ProgressDraft>) => {
    setDrafts((prev) => ({
      ...prev,
      [topicId]: {
        checked: prev[topicId]?.checked ?? false,
        status: prev[topicId]?.status ?? 'COMPLETED',
        duration_hours: prev[topicId]?.duration_hours ?? 1,
        is_revision: prev[topicId]?.is_revision ?? false,
        notes: prev[topicId]?.notes ?? '',
        homework: prev[topicId]?.homework ?? '',
        ...patch,
      },
    }));
  };

  const handleSave = async () => {
    const entries = Object.entries(drafts)
      .filter(([, d]) => d.checked)
      .map(([topic_id, d]) => ({
        topic_id,
        status: d.status,
        duration_hours: d.duration_hours || 1,
        is_revision: d.is_revision,
        notes: d.notes || null,
        homework: d.homework || null,
      }));
    if (entries.length === 0) return;
    setSaving(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await api<{ saved: number }>('PUT', `/api/syllabus/sessions/${encodeURIComponent(sessionId)}/progress`, { entries });
      setStatusMsg(`Saved ${res.saved} topic update(s).`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <details style={{ margin: '0.75rem 0', border: '1px solid var(--gray-200)', borderRadius: 'var(--r-md)', padding: '0.5rem 0.75rem', background: 'var(--gray-50)' }}>
      <summary style={{ cursor: 'pointer', fontSize: '0.8125rem', fontWeight: 700, color: 'var(--gray-700)', display: 'flex', alignItems: 'center', gap: 6 }}>
        <BookOpen size={14} color="var(--blue-600)" /> Optional: Log Syllabus Topics Covered ({topics.length} available)
      </summary>
      <div style={{ marginTop: '0.625rem', maxHeight: 220, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
        {topics.map((t) => {
          const d = drafts[t.id] ?? { checked: false, status: 'COMPLETED' as ProgressStatus, duration_hours: 1, is_revision: false, notes: '', homework: '' };
          return (
            <div key={t.id} style={{ background: 'var(--white)', border: '1px solid var(--gray-200)', borderRadius: 'var(--r-sm)', padding: '0.5rem' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '0.78rem', fontWeight: 600, cursor: 'pointer' }}>
                <input type="checkbox" checked={d.checked} onChange={(e) => updateDraft(t.id, { checked: e.target.checked })} />
                <span>Unit {t.unit_number} · {t.chapter}: {t.topic}</span>
              </label>
              {d.checked && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 80px auto', gap: 6, marginTop: 6, alignItems: 'center' }}>
                  <select className="form-input form-input-sm" value={d.status} onChange={(e) => updateDraft(t.id, { status: e.target.value as ProgressStatus })}>
                    <option value="NOT_STARTED">Not Started</option>
                    <option value="IN_PROGRESS">In Progress</option>
                    <option value="COMPLETED">Completed</option>
                  </select>
                  <input type="number" min={0.5} max={24} step={0.5} className="form-input form-input-sm" value={d.duration_hours} onChange={(e) => updateDraft(t.id, { duration_hours: Number(e.target.value) || 1 })} title="Hours" />
                  <label style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <input type="checkbox" checked={d.is_revision} onChange={(e) => updateDraft(t.id, { is_revision: e.target.checked })} /> Revision
                  </label>
                  <input className="form-input form-input-sm" placeholder="Lecture notes (optional)" value={d.notes} onChange={(e) => updateDraft(t.id, { notes: e.target.value })} style={{ gridColumn: '1 / span 3' }} />
                  <input className="form-input form-input-sm" placeholder="Homework (optional)" value={d.homework} onChange={(e) => updateDraft(t.id, { homework: e.target.value })} style={{ gridColumn: '1 / span 3' }} />
                </div>
              )}
            </div>
          );
        })}
      </div>
      {error && <div style={{ color: 'var(--red-600)', fontSize: '0.75rem', marginTop: 6 }}>{error}</div>}
      {statusMsg && <div style={{ color: 'var(--green-600)', fontSize: '0.75rem', marginTop: 6 }}>{statusMsg}</div>}
      <div style={{ marginTop: 8, textAlign: 'right' }}>
        <button type="button" className="btn btn-secondary btn-xs" onClick={() => void handleSave()} disabled={saving}>
          <Save size={12} /> {saving ? 'Saving…' : 'Save Topic Progress'}
        </button>
      </div>
    </details>
  );
};
