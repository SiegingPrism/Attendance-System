import React, { useCallback, useEffect, useState } from 'react';
import { UserCheck, BarChart3, Send } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import { getTerminology } from '../../utils/terminology';

interface Absentee {
  id: string;
  name: string;
  roll_number: string;
  enrollment_number: string;
}

interface ClassTeacherCohort {
  id: string;
  semester: number;
  division: string;
  department_name: string | null;
  term_name: string | null;
  student_count: number;
  absentees_today: Absentee[];
  pending_corrections: number;
  pending_leaves: number;
}

interface CoordinatorCohort {
  id: string;
  semester: number;
  division: string;
  department_name: string | null;
  term_name: string | null;
  student_count: number;
  conducted: number;
  attended_credit: number;
  percentage: number | null;
  below_threshold: boolean;
}

export const FacultyCohortOversightCard: React.FC = () => {
  const { currentInstitution } = useAttendance();
  const terms = getTerminology(currentInstitution?.institution_type);
  const [teacherCohorts, setTeacherCohorts] = useState<ClassTeacherCohort[]>([]);
  const [coordCohorts, setCoordCohorts] = useState<CoordinatorCohort[]>([]);
  const [notifyTarget, setNotifyTarget] = useState<ClassTeacherCohort | null>(null);
  const [subject, setSubject] = useState('');
  const [message, setMessage] = useState('');
  const [noticeStatus, setNoticeStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api<{
        class_teacher_cohorts: ClassTeacherCohort[];
        coordinator_cohorts: CoordinatorCohort[];
      }>('GET', '/api/cohort-assignments/my-summary');
      setTeacherCohorts(res.class_teacher_cohorts);
      setCoordCohorts(res.coordinator_cohorts);
    } catch {
      // Quietly omit if unavailable
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (teacherCohorts.length === 0 && coordCohorts.length === 0) return null;

  const handleSendNotice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!notifyTarget || !subject.trim() || !message.trim()) return;
    setBusy(true);
    setNoticeStatus(null);
    try {
      const res = await api<{ queued: number }>('POST', `/api/cohort-assignments/${notifyTarget.id}/notify-parents`, {
        subject: subject.trim(),
        message: message.trim(),
      });
      setNoticeStatus(`Queued ${res.queued} parent notice(s) for ${terms.cohortUnit} ${notifyTarget.semester}-${notifyTarget.division}.`);
      setSubject('');
      setMessage('');
      setNotifyTarget(null);
    } catch (err) {
      setNoticeStatus(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card" style={{ marginBottom: '1.25rem', padding: '1rem 1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem' }}>
        <UserCheck size={17} color="var(--blue-600)" />
        <div style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--gray-900)' }}>
          My Assigned Cohort Oversight
        </div>
      </div>

      {noticeStatus && (
        <div className="alert alert-info" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>
          {noticeStatus}
        </div>
      )}

      {teacherCohorts.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '0.75rem', marginBottom: coordCohorts.length > 0 ? '1rem' : 0 }}>
          {teacherCohorts.map((c) => (
            <div key={c.id} style={{ border: '1px solid var(--gray-200)', borderRadius: 'var(--r-md)', padding: '0.75rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                <strong style={{ fontSize: '0.875rem' }}>
                  {terms.cohortUnit} {c.semester} · {c.division}
                </strong>
                <span className="badge badge-info">
                  {currentInstitution?.institution_type === 'SCHOOL' ? 'Class Teacher' : 'Coordinator'}
                </span>
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)', marginBottom: 6 }}>
                {c.student_count} students · {c.absentees_today.length} absent today · {c.pending_corrections} corrections · {c.pending_leaves} leaves
              </div>
              {c.absentees_today.length > 0 && (
                <div style={{ fontSize: '0.72rem', color: 'var(--red-600)', marginBottom: 6 }}>
                  Absent today: {c.absentees_today.slice(0, 5).map((s) => `${s.roll_number} ${s.name}`).join(', ')}
                  {c.absentees_today.length > 5 ? ` +${c.absentees_today.length - 5} more` : ''}
                </div>
              )}
              <button
                type="button"
                className="btn btn-secondary btn-xs"
                onClick={() => setNotifyTarget(c)}
                style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
              >
                <Send size={11} /> Notify Parents
              </button>
            </div>
          ))}
        </div>
      )}

      {coordCohorts.length > 0 && (
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: '0.8rem', fontWeight: 700, color: 'var(--gray-700)', marginBottom: 6 }}>
            <BarChart3 size={14} /> Academic Coordinator — Comparative Cohort Attendance
          </div>
          <div className="table-scroll" style={{ maxHeight: 240 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Cohort</th>
                  <th>Department / Term</th>
                  <th>Students</th>
                  <th>Marks</th>
                  <th>Attendance</th>
                </tr>
              </thead>
              <tbody>
                {coordCohorts.map((c) => (
                  <tr key={c.id}>
                    <td style={{ fontWeight: 600 }}>{terms.cohortUnit} {c.semester} · {c.division}</td>
                    <td>{c.department_name || '—'}{c.term_name ? ` · ${c.term_name}` : ''}</td>
                    <td>{c.student_count}</td>
                    <td>{c.attended_credit}/{c.conducted}</td>
                    <td>
                      <strong style={{ color: c.below_threshold ? 'var(--red-600)' : 'var(--green-600)' }}>
                        {c.percentage === null ? '—' : `${c.percentage}%`}
                      </strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {notifyTarget && (
        <form onSubmit={(e) => void handleSendNotice(e)} style={{ marginTop: '0.75rem', padding: '0.75rem', background: 'var(--gray-50)', borderRadius: 'var(--r-md)', border: '1px solid var(--gray-200)' }}>
          <div style={{ fontWeight: 600, fontSize: '0.8rem', marginBottom: 6 }}>
            Send Parent Notice — {terms.cohortUnit} {notifyTarget.semester} · {notifyTarget.division}
          </div>
          <input
            className="form-input form-input-sm"
            placeholder="Subject"
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            required
            style={{ marginBottom: 6 }}
          />
          <textarea
            className="form-input form-input-sm"
            placeholder="Message to parents/guardians..."
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            rows={2}
            required
            style={{ marginBottom: 6 }}
          />
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="submit" className="btn btn-primary btn-xs" disabled={busy}>Queue Notices</button>
            <button type="button" className="btn btn-ghost btn-xs" onClick={() => setNotifyTarget(null)}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
};
