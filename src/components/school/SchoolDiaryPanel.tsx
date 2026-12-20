import React, { useCallback, useEffect, useState } from 'react';
import { BookOpen, Plus, Trash2, AlertCircle } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';

interface DiaryEntry {
  id: string;
  semester: number;
  division: string;
  subject_name?: string | null;
  subject_code?: string | null;
  title: string;
  content: string;
  due_date?: string | null;
  entry_type: 'HOMEWORK' | 'NOTICE' | 'REMARK';
  created_by_name: string;
  created_at: string;
}

interface SchoolDiaryPanelProps {
  canPost?: boolean;
}

export const SchoolDiaryPanel: React.FC<SchoolDiaryPanelProps> = ({ canPost = false }) => {
  const { subjects } = useAttendance();
  const [entries, setEntries] = useState<DiaryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [showForm, setShowForm] = useState(false);

  const [semester, setSemester] = useState(8);
  const [division, setDivision] = useState('A');
  const [subjectId, setSubjectId] = useState('');
  const [entryType, setEntryType] = useState<'HOMEWORK' | 'NOTICE' | 'REMARK'>('HOMEWORK');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api<{ entries: DiaryEntry[] }>('GET', '/api/school/diary');
      setEntries(res.entries);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api('POST', '/api/school/diary', {
        semester,
        division,
        subject_id: subjectId || null,
        entry_type: entryType,
        title: title.trim(),
        content: content.trim(),
        due_date: dueDate || null,
      });
      setTitle('');
      setContent('');
      setDueDate('');
      setShowForm(false);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await api('DELETE', `/api/school/diary/${id}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="section" style={{ marginTop: '1.25rem' }}>
      <div className="section-head" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
        <div>
          <div className="section-title">
            <BookOpen size={16} color="var(--blue-600)" /> Homework &amp; Digital Diary
          </div>
          <div className="section-subtitle">
            {canPost ? 'Post daily homework, class notices, and parent remarks.' : 'Daily homework and updates from your teachers.'}
          </div>
        </div>
        {canPost && (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setShowForm((v) => !v)}>
            <Plus size={13} /> {showForm ? 'Close' : 'New Entry'}
          </button>
        )}
      </div>

      {error && (
        <div className="alert alert-danger" style={{ marginBottom: '0.75rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <AlertCircle size={15} /> {error}
        </div>
      )}

      {canPost && showForm && (
        <form onSubmit={(e) => void handleSubmit(e)} style={{ display: 'grid', gap: '0.65rem', padding: '1rem', borderRadius: 'var(--r-md)', background: 'var(--gray-50)', border: '1px solid var(--gray-200)', marginBottom: '1rem' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.5rem' }}>
            <select className="form-select form-select-sm" value={semester} onChange={(e) => setSemester(Number(e.target.value))}>
              {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((g) => <option key={g} value={g}>Grade {g}</option>)}
            </select>
            <select className="form-select form-select-sm" value={division} onChange={(e) => setDivision(e.target.value)}>
              {['A', 'B', 'C', 'D'].map((d) => <option key={d} value={d}>Section {d}</option>)}
            </select>
            <select className="form-select form-select-sm" value={entryType} onChange={(e) => setEntryType(e.target.value as DiaryEntry['entry_type'])}>
              <option value="HOMEWORK">Homework</option>
              <option value="NOTICE">Class Notice</option>
              <option value="REMARK">Parent Remark</option>
            </select>
            <select className="form-select form-select-sm" value={subjectId} onChange={(e) => setSubjectId(e.target.value)}>
              <option value="">General (No Subject)</option>
              {subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <input type="date" className="form-input form-input-sm" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          </div>
          <input required className="form-input form-input-sm" placeholder="Title (e.g. Chapter 5 Worksheet)" value={title} onChange={(e) => setTitle(e.target.value)} />
          <textarea required className="form-input form-input-sm" rows={3} placeholder="Details, page numbers, or instructions for parents/students…" value={content} onChange={(e) => setContent(e.target.value)} />
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
              {busy ? 'Posting…' : 'Post to Diary'}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div style={{ fontSize: '0.85rem', color: 'var(--gray-500)' }}>Loading diary…</div>
      ) : entries.length === 0 ? (
        <div style={{ fontSize: '0.85rem', color: 'var(--gray-500)' }}>No diary entries posted yet.</div>
      ) : (
        <div style={{ display: 'grid', gap: '0.6rem' }}>
          {entries.map((entry) => (
            <div key={entry.id} style={{ padding: '0.85rem 1rem', borderRadius: 'var(--r-md)', border: '1px solid var(--gray-200)', background: '#fff' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.5rem' }}>
                <div>
                  <span style={{ fontSize: '0.68rem', fontWeight: 700, padding: '0.15rem 0.5rem', borderRadius: 'var(--r-full)', background: entry.entry_type === 'HOMEWORK' ? 'var(--blue-50)' : entry.entry_type === 'NOTICE' ? 'var(--amber-50)' : 'var(--green-50)', color: entry.entry_type === 'HOMEWORK' ? 'var(--blue-700)' : entry.entry_type === 'NOTICE' ? 'var(--amber-700)' : 'var(--green-700)', marginRight: '0.45rem' }}>
                    {entry.entry_type}
                  </span>
                  <strong style={{ fontSize: '0.9rem', color: 'var(--gray-900)' }}>{entry.title}</strong>
                </div>
                {canPost && (
                  <button type="button" className="btn btn-xs btn-secondary" onClick={() => void handleDelete(entry.id)} title="Delete entry">
                    <Trash2 size={12} />
                  </button>
                )}
              </div>
              <p style={{ margin: '0.4rem 0', fontSize: '0.83rem', color: 'var(--gray-700)', lineHeight: 1.5 }}>{entry.content}</p>
              <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                Grade {entry.semester} {entry.division}
                {entry.subject_name ? ` · ${entry.subject_name}` : ''}
                {entry.due_date ? ` · Due ${entry.due_date}` : ''}
                {` · ${entry.created_by_name}`}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
