import React, { useCallback, useEffect, useState } from 'react';
import { CalendarOff } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

interface FacultyLeave {
  id: string;
  leave_type: string;
  start_date: string;
  end_date: string;
  reason: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED';
  admin_comment: string | null;
}

export const FacultyLeaveCard: React.FC = () => {
  const [requests, setRequests] = useState<FacultyLeave[]>([]);
  const [leaveType, setLeaveType] = useState('CASUAL');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api<{ requests: FacultyLeave[] }>('GET', '/api/faculty-leave');
      setRequests(res.requests);
    } catch {
      // Quietly omit
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!startDate || !endDate || !reason.trim()) return;
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      await api('POST', '/api/faculty-leave', {
        leave_type: leaveType,
        start_date: startDate,
        end_date: endDate,
        reason: reason.trim(),
      });
      setStartDate('');
      setEndDate('');
      setReason('');
      setMsg('Leave request submitted.');
      await load();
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
        <strong style={{ fontSize: '0.95rem', color: 'var(--gray-900)' }}>My Leave Applications</strong>
      </div>
      <form onSubmit={(e) => void submit(e)} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))', gap: 6, marginBottom: '0.75rem' }}>
        <select className="form-input form-input-sm" value={leaveType} onChange={(e) => setLeaveType(e.target.value)}>
          <option value="CASUAL">Casual</option>
          <option value="MEDICAL">Medical</option>
          <option value="ACADEMIC">Academic</option>
          <option value="EMERGENCY">Emergency</option>
          <option value="OTHER">Other</option>
        </select>
        <input type="date" className="form-input form-input-sm" value={startDate} onChange={(e) => setStartDate(e.target.value)} required />
        <input type="date" className="form-input form-input-sm" value={endDate} onChange={(e) => setEndDate(e.target.value)} required />
        <input className="form-input form-input-sm" placeholder="Reason..." value={reason} onChange={(e) => setReason(e.target.value)} required />
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>Apply Leave</button>
      </form>
      {error && <div style={{ color: 'var(--red-600)', fontSize: '0.75rem', marginBottom: 6 }}>{error}</div>}
      {msg && <div style={{ color: 'var(--green-600)', fontSize: '0.75rem', marginBottom: 6 }}>{msg}</div>}
      {requests.length > 0 && (
        <div className="table-scroll" style={{ maxHeight: 200 }}>
          <table className="data-table">
            <thead><tr><th>Type</th><th>Dates</th><th>Reason</th><th>Status</th></tr></thead>
            <tbody>
              {requests.map((r) => (
                <tr key={r.id}>
                  <td>{r.leave_type}</td>
                  <td>{r.start_date} → {r.end_date}</td>
                  <td>{r.reason}{r.admin_comment ? ` (${r.admin_comment})` : ''}</td>
                  <td><span className={`badge ${r.status === 'APPROVED' ? 'badge-success' : r.status === 'REJECTED' ? 'badge-danger' : 'badge-warning'}`}>{r.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
