import React, { useCallback, useEffect, useState } from 'react';
import { FlaskConical, Plus, Trash2, AlertTriangle, Split, Download, Printer } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import { exportToCSV } from '../../utils/exportUtils';

interface Batch {
  id: string;
  class_id: string;
  name: string;
  batch_type: 'PRACTICAL' | 'LAB' | 'TUTORIAL' | 'WORKSHOP';
  subject_code: string;
  subject_name: string;
  semester: number;
  division: string;
  faculty_name: string | null;
  room: string;
  day_of_week: string;
  schedule_time: string;
  duration_hours: number;
  capacity: number | null;
  member_count: number;
  over_capacity: boolean;
}

interface BatchAnalytic {
  batch_id: string;
  name: string;
  batch_type: string;
  subject_code: string;
  subject_name: string;
  room: string;
  conducted_marks: number;
  attended_credit: number;
  percentage: number | null;
  experiments_completed: number;
}

export const BatchesTab: React.FC = () => {
  const { classes, subjects, facultyList, academicTerms, permissions } = useAttendance();
  const canManage = permissions.length === 0 || permissions.includes('classes.manage');

  const [batches, setBatches] = useState<Batch[]>([]);
  const [conflicts, setConflicts] = useState<Array<{ type: string; detail: string }>>([]);
  const [analytics, setAnalytics] = useState<BatchAnalytic[]>([]);
  const [classId, setClassId] = useState('');
  const [name, setName] = useState('');
  const [batchType, setBatchType] = useState<'PRACTICAL' | 'LAB' | 'TUTORIAL' | 'WORKSHOP'>('PRACTICAL');
  const [room, setRoom] = useState('');
  const [dayOfWeek, setDayOfWeek] = useState('Monday');
  const [scheduleTime, setScheduleTime] = useState('02:00 PM - 04:00 PM');
  const [facultyId, setFacultyId] = useState('');
  const [capacity, setCapacity] = useState('25');
  const [splitCount, setSplitCount] = useState(2);
  const [splitStrategy, setSplitStrategy] = useState<'ROLL_NUMBER' | 'NAME' | 'EQUAL'>('ROLL_NUMBER');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const activeTermId = academicTerms.find((t) => t.status === 'ACTIVE')?.id ?? null;

  const load = useCallback(async () => {
    try {
      const [bRes, cRes, aRes] = await Promise.all([
        api<{ batches: Batch[] }>('GET', '/api/batches'),
        api<{ conflicts: Array<{ type: string; detail: string }> }>('GET', '/api/batches/conflicts'),
        api<{ batches: BatchAnalytic[] }>('GET', '/api/batches/analytics'),
      ]);
      setBatches(bRes.batches);
      setConflicts(cRes.conflicts);
      setAnalytics(aRes.batches);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const targetClassId = classId || classes[0]?.id || '';

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetClassId || !name.trim()) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api('POST', '/api/batches', {
        class_id: targetClassId,
        term_id: activeTermId,
        name: name.trim(),
        batch_type: batchType,
        faculty_id: facultyId || null,
        room,
        day_of_week: dayOfWeek,
        schedule_time: scheduleTime,
        capacity: Number(capacity) || null,
      });
      setName('');
      setMessage('Batch created.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAutoSplit = async () => {
    if (!targetClassId) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const cls = classes.find((c) => c.id === targetClassId);
      const res = await api<{ batches: Array<{ name: string; member_count: number }>; total_students: number }>('POST', '/api/batches/auto-split', {
        class_id: targetClassId,
        term_id: activeTermId,
        num_batches: splitCount,
        prefix: cls?.division || 'B',
        strategy: splitStrategy,
        batch_type: batchType,
        capacity: Number(capacity) || null,
      });
      setMessage(`Split ${res.total_students} students into ${res.batches.map((b) => `${b.name} (${b.member_count})`).join(', ')}.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id: string) => {
    setBusy(true);
    try {
      await api('DELETE', `/api/batches/${id}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const exportCSV = () => {
    exportToCSV(
      'Batch_Analytics_Report',
      ['Batch', 'Type', 'Subject', 'Lab/Room', 'Marks', 'Attended Credit', 'Attendance %', 'Experiments Completed'],
      analytics.map((a) => [a.name, a.batch_type, `${a.subject_code} ${a.subject_name}`, a.room, a.conducted_marks, a.attended_credit, a.percentage === null ? '—' : `${a.percentage}%`, a.experiments_completed]),
    );
  };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)', display: 'flex', alignItems: 'center', gap: 6 }}>
            <FlaskConical size={17} color="var(--blue-600)" /> Practical, Lab &amp; Tutorial Batches
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--gray-500)' }}>
            Subdivisions of existing classes — keeps enrollments, syllabus, and attendance totals unified
          </div>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={exportCSV}>
            <Download size={13} /> Export CSV
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => window.print()}>
            <Printer size={13} /> Print / PDF
          </button>
        </div>
      </div>

      {conflicts.length > 0 && (
        <div className="alert alert-warning" style={{ marginBottom: '1rem', flexDirection: 'column', alignItems: 'flex-start', gap: 4 }}>
          <div style={{ fontWeight: 700, fontSize: '0.82rem', display: 'flex', alignItems: 'center', gap: 6 }}>
            <AlertTriangle size={14} /> {conflicts.length} Batch Conflict{conflicts.length === 1 ? '' : 's'} Detected
          </div>
          {conflicts.slice(0, 6).map((c, i) => (
            <div key={i} style={{ fontSize: '0.75rem' }}><strong>{c.type}:</strong> {c.detail}</div>
          ))}
        </div>
      )}

      {canManage && classes.length > 0 && (
        <div className="card" style={{ padding: '0.875rem', marginBottom: '1rem' }}>
          <form onSubmit={(e) => void handleCreate(e)} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))', gap: '0.5rem', marginBottom: '0.75rem' }}>
            <select className="form-input form-input-sm" value={targetClassId} onChange={(e) => setClassId(e.target.value)}>
              {classes.map((c) => {
                const sub = subjects.find((s) => s.id === c.subject_id);
                return <option key={c.id} value={c.id}>{sub?.code || 'CLS'} · Sem {c.semester}-{c.division}</option>;
              })}
            </select>
            <input className="form-input form-input-sm" placeholder="Batch name (e.g. A1)" value={name} onChange={(e) => setName(e.target.value)} required />
            <select className="form-input form-input-sm" value={batchType} onChange={(e) => setBatchType(e.target.value as Batch['batch_type'])}>
              <option value="PRACTICAL">Practical</option>
              <option value="LAB">Lab</option>
              <option value="TUTORIAL">Tutorial</option>
              <option value="WORKSHOP">Workshop</option>
            </select>
            <input className="form-input form-input-sm" placeholder="Lab / Room" value={room} onChange={(e) => setRoom(e.target.value)} />
            <select className="form-input form-input-sm" value={dayOfWeek} onChange={(e) => setDayOfWeek(e.target.value)}>
              {['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'].map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
            <input className="form-input form-input-sm" placeholder="Time slot" value={scheduleTime} onChange={(e) => setScheduleTime(e.target.value)} />
            <select className="form-input form-input-sm" value={facultyId} onChange={(e) => setFacultyId(e.target.value)}>
              <option value="">Class faculty</option>
              {facultyList.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
            <input type="number" className="form-input form-input-sm" placeholder="Capacity" value={capacity} onChange={(e) => setCapacity(e.target.value)} min={1} />
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
              <Plus size={13} /> Add Batch
            </button>
          </form>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap', paddingTop: '0.625rem', borderTop: '1px solid var(--gray-100)', fontSize: '0.78rem' }}>
            <Split size={14} color="var(--blue-600)" />
            <strong>Auto-split selected class into:</strong>
            <input type="number" min={2} max={10} value={splitCount} onChange={(e) => setSplitCount(Number(e.target.value) || 2)} className="form-input form-input-sm" style={{ width: 65 }} />
            <select className="form-input form-input-sm" value={splitStrategy} onChange={(e) => setSplitStrategy(e.target.value as 'ROLL_NUMBER' | 'NAME' | 'EQUAL')} style={{ width: 'auto' }}>
              <option value="ROLL_NUMBER">By Roll Number</option>
              <option value="NAME">Alphabetical</option>
              <option value="EQUAL">Round-Robin Equal</option>
            </select>
            <button type="button" className="btn btn-secondary btn-xs" onClick={() => void handleAutoSplit()} disabled={busy}>
              Run Auto-Split
            </button>
          </div>
        </div>
      )}

      {error && <div className="alert alert-danger" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{error}</div>}
      {message && <div className="alert alert-success" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{message}</div>}

      <div className="table-scroll" style={{ maxHeight: 460 }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Batch</th>
              <th>Type</th>
              <th>Class</th>
              <th>Lab / Schedule</th>
              <th>Faculty</th>
              <th>Students / Cap</th>
              <th>Attendance</th>
              {canManage && <th style={{ textAlign: 'right' }}>Actions</th>}
            </tr>
          </thead>
          <tbody>
            {batches.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 8 : 7} style={{ textAlign: 'center', color: 'var(--gray-400)', padding: '1.5rem' }}>
                  No practical, lab, or tutorial batches configured yet.
                </td>
              </tr>
            ) : (
              batches.map((b) => {
                const stat = analytics.find((a) => a.batch_id === b.id);
                return (
                  <tr key={b.id}>
                    <td><strong>{b.name}</strong></td>
                    <td><span className="badge badge-info">{b.batch_type}</span></td>
                    <td>{b.subject_code} · Sem {b.semester}-{b.division}</td>
                    <td>
                      <div>{b.room || '—'}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>{b.day_of_week} {b.schedule_time}</div>
                    </td>
                    <td>{b.faculty_name || '—'}</td>
                    <td>
                      <strong style={{ color: b.over_capacity ? 'var(--red-600)' : undefined }}>
                        {b.member_count}{b.capacity ? ` / ${b.capacity}` : ''}
                      </strong>
                    </td>
                    <td>{stat && stat.percentage !== null ? `${stat.percentage}%` : '—'}</td>
                    {canManage && (
                      <td style={{ textAlign: 'right' }}>
                        <button type="button" className="btn btn-ghost btn-sm" style={{ color: 'var(--red-600)' }} onClick={() => void handleDelete(b.id)} disabled={busy}>
                          <Trash2 size={13} />
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
