import React, { useCallback, useEffect, useState } from 'react';
import { CalendarOff, CheckCircle2, XCircle, UserPlus } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';

interface LeaveRequest {
  id: string;
  faculty_name: string;
  employee_id: string;
  leave_type: string;
  start_date: string;
  end_date: string;
  reason: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED';
}

interface ImpactedClass {
  class_id: string;
  subject_code: string;
  subject_name: string;
  date: string;
  schedule_time: string;
  suggestions: Array<{ faculty_id: string; name: string; same_department: boolean; assigned_classes: number }>;
}

export const FacultyLeaveTab: React.FC = () => {
  const { assignSubstitute, permissions } = useAttendance();
  const canManage = permissions.length === 0 || permissions.includes('faculty.manage');
  const [requests, setRequests] = useState<LeaveRequest[]>([]);
  const [impacted, setImpacted] = useState<ImpactedClass[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api<{ requests: LeaveRequest[] }>('GET', '/api/faculty-leave');
      setRequests(res.requests);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleReview = async (id: string, action: 'APPROVE' | 'REJECT') => {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const res = await api<{ impacted_classes: ImpactedClass[] }>('PUT', `/api/faculty-leave/${id}/review`, { action, comment: '' });
      setImpacted(res.impacted_classes || []);
      setMsg(`Leave ${action === 'APPROVE' ? 'approved' : 'rejected'}.${res.impacted_classes?.length ? ` ${res.impacted_classes.length} class(es) need substitutes.` : ''}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAssignSub = async (cls: ImpactedClass, facId: string, facName: string) => {
    setBusy(true);
    try {
      await assignSubstitute({
        classId: cls.class_id,
        substituteFacultyId: facId,
        date: cls.date,
        reason: 'Auto-suggested for faculty leave',
      });
      setMsg(`Assigned ${facName} to ${cls.subject_code} on ${cls.date}.`);
      setImpacted((prev) => prev.filter((i) => !(i.class_id === cls.class_id && i.date === cls.date)));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card" style={{ marginTop: '1.25rem', padding: '1rem 1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: '0.75rem' }}>
        <CalendarOff size={17} color="var(--blue-600)" />
        <div>
          <div style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--gray-900)' }}>
            Faculty Leave &amp; Auto Substitute Suggestions
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)' }}>
            Conflict-free, workload-balanced substitute recommendations generated on approval
          </div>
        </div>
      </div>

      {error && <div className="alert alert-danger" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{error}</div>}
      {msg && <div className="alert alert-success" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{msg}</div>}

      {impacted.length > 0 && (
        <div className="alert alert-info" style={{ marginBottom: '0.875rem', flexDirection: 'column', alignItems: 'flex-start', gap: 6 }}>
          <strong style={{ fontSize: '0.82rem' }}>Suggested Substitutes for Impacted Classes</strong>
          {impacted.map((cls) => (
            <div key={`${cls.class_id}-${cls.date}`} style={{ fontSize: '0.75rem', width: '100%', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
              <span><strong>{cls.subject_code}</strong> · {cls.date} ({cls.schedule_time})</span>
              <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                {cls.suggestions.length === 0 ? (
                  <span style={{ color: 'var(--gray-500)' }}>No free substitutes found</span>
                ) : (
                  cls.suggestions.slice(0, 3).map((s) => (
                    <button key={s.faculty_id} type="button" className="btn btn-xs btn-secondary" disabled={busy} onClick={() => void handleAssignSub(cls, s.faculty_id, s.name)}>
                      <UserPlus size={11} /> {s.name} ({s.assigned_classes} cls{s.same_department ? ', same dept' : ''})
                    </button>
                  ))
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="table-scroll" style={{ maxHeight: 280 }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Faculty</th>
              <th>Type</th>
              <th>Dates</th>
              <th>Reason</th>
              <th>Status</th>
              {canManage && <th style={{ textAlign: 'right' }}>Actions</th>}
            </tr>
          </thead>
          <tbody>
            {requests.length === 0 ? (
              <tr><td colSpan={canManage ? 6 : 5} style={{ textAlign: 'center', color: 'var(--gray-400)', padding: '1rem' }}>No faculty leave requests.</td></tr>
            ) : (
              requests.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.faculty_name}</strong> ({r.employee_id})</td>
                  <td>{r.leave_type}</td>
                  <td>{r.start_date} → {r.end_date}</td>
                  <td>{r.reason}</td>
                  <td><span className={`badge ${r.status === 'APPROVED' ? 'badge-success' : r.status === 'REJECTED' ? 'badge-danger' : 'badge-warning'}`}>{r.status}</span></td>
                  {canManage && (
                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                      {r.status === 'PENDING' && (
                        <>
                          <button type="button" className="btn btn-xs btn-primary" disabled={busy} onClick={() => void handleReview(r.id, 'APPROVE')} style={{ marginRight: 4 }}>
                            <CheckCircle2 size={11} /> Approve
                          </button>
                          <button type="button" className="btn btn-xs btn-danger" disabled={busy} onClick={() => void handleReview(r.id, 'REJECT')}>
                            <XCircle size={11} /> Reject
                          </button>
                        </>
                      )}
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
