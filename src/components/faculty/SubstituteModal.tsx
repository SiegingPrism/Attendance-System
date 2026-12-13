import React, { useState } from 'react';
import { useAttendance } from '../../context/AttendanceContext';
import { X, UserCheck, Trash2, AlertCircle } from 'lucide-react';
import { errorMessage } from '../../api/client';

interface SubstituteModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export const SubstituteModal: React.FC<SubstituteModalProps> = ({ isOpen, onClose }) => {
  const { currentFaculty, classes, subjects, facultyList, substitutions, assignSubstitute, cancelSubstitution } = useAttendance();
  const myClasses = classes.filter((c) => c.faculty_id === currentFaculty?.id);
  const otherFaculty = facultyList.filter((f) => f.id !== currentFaculty?.id);

  const [classId, setClassId] = useState(myClasses[0]?.id ?? '');
  const [subFacultyId, setSubFacultyId] = useState(otherFaculty[0]?.id ?? '');
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen || !currentFaculty) return null;

  const activeClassId = myClasses.some((c) => c.id === classId) ? classId : (myClasses[0]?.id ?? '');
  const activeSubId = otherFaculty.some((f) => f.id === subFacultyId) ? subFacultyId : (otherFaculty[0]?.id ?? '');

  const relevantSubs = substitutions.filter(
    (s) => s.original_faculty_id === currentFaculty.id || s.substitute_faculty_id === currentFaculty.id,
  );

  const handleAssign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeClassId || !activeSubId || saving) return;
    setSaving(true);
    setError(null);
    try {
      await assignSubstitute({
        classId: activeClassId,
        substituteFacultyId: activeSubId,
        date,
        reason: reason.trim() || undefined,
      });
      setReason('');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-box" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <UserCheck size={18} color="var(--blue-600)" />
            <h2 style={{ margin: 0, fontSize: '1.0625rem', fontWeight: 700 }}>Substitute Faculty Management</h2>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="modal-body">
          <form onSubmit={handleAssign} style={{ display: 'grid', gap: '0.75rem', marginBottom: '1rem' }}>
            <div className="form-group">
              <label className="form-label">Class</label>
              <select className="form-select" value={activeClassId} onChange={(e) => setClassId(e.target.value)} required>
                {myClasses.map((c) => {
                  const sub = subjects.find((s) => s.id === c.subject_id);
                  return (
                    <option key={c.id} value={c.id}>
                      {sub?.code || 'CLS'} — {sub?.name || 'Class'} (Sem {c.semester}-{c.division})
                    </option>
                  );
                })}
              </select>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
              <div className="form-group">
                <label className="form-label">Substitute Faculty</label>
                <select className="form-select" value={activeSubId} onChange={(e) => setSubFacultyId(e.target.value)} required>
                  {otherFaculty.map((f) => (
                    <option key={f.id} value={f.id}>{f.name} ({f.employee_id})</option>
                  ))}
                </select>
              </div>
              <div className="form-group">
                <label className="form-label">Date</label>
                <input type="date" className="form-input" value={date} onChange={(e) => setDate(e.target.value)} required />
              </div>
            </div>

            <div className="form-group">
              <label className="form-label">Reason (optional)</label>
              <input
                type="text"
                className="form-input"
                placeholder="e.g. Conference / Medical leave"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={300}
              />
            </div>

            {error && (
              <div className="alert alert-danger" style={{ fontSize: '0.8125rem' }}>
                <AlertCircle size={15} style={{ flexShrink: 0 }} />
                <span>{error}</span>
              </div>
            )}

            <button type="submit" className="btn btn-primary" disabled={saving || !activeClassId || !activeSubId}>
              {saving ? 'Assigning…' : 'Assign Substitute'}
            </button>
          </form>

          {relevantSubs.length > 0 && (
            <div>
              <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--gray-500)', textTransform: 'uppercase', marginBottom: 6 }}>
                Scheduled Substitutions
              </div>
              <div style={{ display: 'grid', gap: 6 }}>
                {relevantSubs.map((s) => {
                  const cls = classes.find((c) => c.id === s.class_id);
                  const sub = subjects.find((x) => x.id === cls?.subject_id);
                  const subFac = facultyList.find((f) => f.id === s.substitute_faculty_id);
                  return (
                    <div
                      key={s.id}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        padding: '0.5rem 0.75rem',
                        borderRadius: 'var(--r-sm)',
                        border: '1px solid var(--border)',
                        fontSize: '0.8125rem',
                      }}
                    >
                      <div>
                        <strong>{sub?.name || 'Class'}</strong> on <strong>{s.date}</strong> → {subFac?.name || s.substitute_faculty_id}
                        {s.reason && <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>{s.reason}</div>}
                      </div>
                      <button
                        type="button"
                        className="btn btn-ghost btn-xs"
                        style={{ color: 'var(--red-600)' }}
                        onClick={() => void cancelSubstitution(s.id)}
                        aria-label="Cancel substitution"
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
