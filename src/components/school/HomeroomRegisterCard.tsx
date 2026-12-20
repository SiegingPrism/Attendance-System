import React, { useCallback, useEffect, useState } from 'react';
import { CheckCheck, Bell, RefreshCw, CheckCircle2, AlertCircle } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

type MarkStatus = 'PRESENT' | 'ABSENT' | 'LATE' | 'HALF_DAY' | 'EXCUSED';

interface HomeroomStudent {
  id: string;
  name: string;
  roll_number: string;
  enrollment_number: string;
  semester: number;
  division: string;
  today_status: MarkStatus | null;
}

export const HomeroomRegisterCard: React.FC = () => {
  const [grade, setGrade] = useState(8);
  const [section, setSection] = useState('A');
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [students, setStudents] = useState<HomeroomStudent[]>([]);
  const [marks, setMarks] = useState<Record<string, MarkStatus>>({});
  const [notifyParents, setNotifyParents] = useState(true);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    setNotice('');
    try {
      const res = await api<{ students: HomeroomStudent[] }>(
        'GET',
        `/api/school/homeroom/students?semester=${grade}&division=${encodeURIComponent(section)}&date=${date}`,
      );
      setStudents(res.students);
      const next: Record<string, MarkStatus> = {};
      for (const s of res.students) {
        next[s.id] = s.today_status ?? 'PRESENT';
      }
      setMarks(next);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [grade, section, date]);

  useEffect(() => {
    void load();
  }, [load]);

  const markAllPresent = () => {
    const next: Record<string, MarkStatus> = {};
    for (const s of students) next[s.id] = 'PRESENT';
    setMarks(next);
  };

  const handleSave = async () => {
    if (students.length === 0) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const res = await api<{ marked: number; parent_alerts: number }>('POST', '/api/school/homeroom/mark', {
        semester: grade,
        division: section,
        date,
        notify_parents: notifyParents,
        marks: students.map((s) => ({ student_id: s.id, status: marks[s.id] ?? 'PRESENT' })),
      });
      setNotice(
        `Saved roll call for ${res.marked} student(s).` +
          (res.parent_alerts > 0 ? ` Queued ${res.parent_alerts} parent alert(s).` : ''),
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const absentCount = students.filter((s) => marks[s.id] === 'ABSENT').length;
  const lateCount = students.filter((s) => marks[s.id] === 'LATE').length;
  const halfDayCount = students.filter((s) => marks[s.id] === 'HALF_DAY').length;

  return (
    <div className="section" style={{ marginTop: '1.25rem' }}>
      <div className="section-head" style={{ flexWrap: 'wrap', gap: '0.75rem' }}>
        <div>
          <div className="section-title">
            <CheckCheck size={16} color="var(--blue-600)" /> Daily Homeroom Register
          </div>
          <div className="section-subtitle">
            One-screen roll call — everyone defaults to Present, tap absentees or late arrivals.
          </div>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <select className="form-select form-select-sm" style={{ width: 'auto' }} value={grade} onChange={(e) => setGrade(Number(e.target.value))}>
            {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((g) => (
              <option key={g} value={g}>Grade {g}</option>
            ))}
          </select>
          <select className="form-select form-select-sm" style={{ width: 'auto' }} value={section} onChange={(e) => setSection(e.target.value)}>
            {['A', 'B', 'C', 'D'].map((sec) => (
              <option key={sec} value={sec}>Section {sec}</option>
            ))}
          </select>
          <input type="date" className="form-input form-input-sm" style={{ width: 'auto' }} value={date} onChange={(e) => setDate(e.target.value)} />
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-danger" style={{ marginBottom: '0.75rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <AlertCircle size={15} /> {error}
        </div>
      )}
      {notice && (
        <div className="alert" style={{ marginBottom: '0.75rem', background: 'var(--green-50)', border: '1px solid var(--green-200)', color: 'var(--green-700)', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <CheckCircle2 size={15} /> {notice}
        </div>
      )}

      {loading ? (
        <div style={{ padding: '1rem', fontSize: '0.85rem', color: 'var(--gray-500)' }}>Loading section roster…</div>
      ) : students.length === 0 ? (
        <div style={{ padding: '1rem', fontSize: '0.85rem', color: 'var(--gray-500)' }}>
          No students found in Grade {grade} Section {section}.
        </div>
      ) : (
        <>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '0.75rem' }}>
            <div style={{ fontSize: '0.8rem', color: 'var(--gray-600)' }}>
              Total: <strong>{students.length}</strong> · Absent: <strong style={{ color: 'var(--red-600)' }}>{absentCount}</strong> · Late: <strong style={{ color: 'var(--amber-600)' }}>{lateCount}</strong> · Half-Day: <strong>{halfDayCount}</strong>
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.8rem', color: 'var(--gray-700)', cursor: 'pointer' }}>
                <input type="checkbox" checked={notifyParents} onChange={(e) => setNotifyParents(e.target.checked)} />
                <Bell size={13} color="var(--blue-600)" /> Send parent alerts for Absent / Late
              </label>
              <button type="button" className="btn btn-secondary btn-sm" onClick={markAllPresent}>
                Mark All Present
              </button>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleSave()} disabled={saving}>
                {saving ? 'Saving…' : 'Save Daily Roll Call'}
              </button>
            </div>
          </div>

          <div style={{ display: 'grid', gap: '0.45rem', maxHeight: 360, overflowY: 'auto' }}>
            {students.map((s) => {
              const cur = marks[s.id] ?? 'PRESENT';
              return (
                <div
                  key={s.id}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '0.75rem',
                    padding: '0.55rem 0.85rem',
                    borderRadius: 'var(--r-md)',
                    border: '1px solid var(--gray-200)',
                    background: cur === 'ABSENT' ? 'var(--red-50)' : cur === 'LATE' ? 'var(--amber-50)' : '#fff',
                    flexWrap: 'wrap',
                  }}
                >
                  <div>
                    <div style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--gray-900)' }}>
                      {s.roll_number}. {s.name}
                    </div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>{s.enrollment_number}</div>
                  </div>
                  <div style={{ display: 'flex', gap: '0.3rem', flexWrap: 'wrap' }}>
                    {(['PRESENT', 'ABSENT', 'LATE', 'HALF_DAY', 'EXCUSED'] as MarkStatus[]).map((st) => {
                      const active = cur === st;
                      const label = st === 'HALF_DAY' ? 'Half Day' : st[0] + st.slice(1).toLowerCase();
                      return (
                        <button
                          key={st}
                          type="button"
                          onClick={() => setMarks((prev) => ({ ...prev, [s.id]: st }))}
                          className={`btn btn-xs ${active ? (st === 'ABSENT' ? 'btn-danger' : 'btn-primary') : 'btn-secondary'}`}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
};
