import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, MailCheck, Send, ShieldCheck } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';

interface BatchRow { id: string; report_month: string; status: string; created_at: string; approved_at: string | null; distributed_at: string | null; }
interface VerificationRow { id: string; student_name: string; guardian_email: string; status: string; verified_at: string | null; expires_at: string; }

export const MonthlyReportsTab: React.FC = () => {
  const { students } = useAttendance();
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [batches, setBatches] = useState<BatchRow[]>([]);
  const [verifications, setVerifications] = useState<VerificationRow[]>([]);
  const [studentId, setStudentId] = useState('');
  const [guardianEmail, setGuardianEmail] = useState('');
  const [dayOfMonth, setDayOfMonth] = useState(1);
  const [enabled, setEnabled] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [bRes, vRes, sRes] = await Promise.all([
        api<{ batches: BatchRow[] }>('GET', '/api/monthly-reports/batches'),
        api<{ verifications: VerificationRow[] }>('GET', '/api/monthly-reports/guardian-verifications'),
        api<{ day_of_month: number; enabled: number | boolean }>('GET', '/api/monthly-reports/schedule'),
      ]);
      setBatches(bRes.batches);
      setVerifications(vRes.verifications);
      setDayOfMonth(sRes.day_of_month || 1);
      setEnabled(Boolean(sRes.enabled));
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const handleSaveSchedule = async () => {
    setError(null); setMsg(null);
    try {
      await api('PUT', '/api/monthly-reports/schedule', { day_of_month: dayOfMonth, enabled });
      setMsg('Monthly delivery schedule saved.');
    } catch (err) { setError(errorMessage(err)); }
  };

  const handleGenerate = async () => {
    setError(null); setMsg(null);
    try {
      await api('POST', '/api/monthly-reports/generate', { report_month: month });
      setMsg(`Generated draft monthly report for ${month}.`);
      await load();
    } catch (err) { setError(errorMessage(err)); }
  };

  const handleRequestVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!studentId || !guardianEmail) return;
    setError(null); setMsg(null);
    try {
      await api('POST', '/api/monthly-reports/guardian-verifications', { student_id: studentId, guardian_email: guardianEmail });
      setGuardianEmail('');
      setMsg('Verification link queued for guardian email ownership check.');
      await load();
    } catch (err) { setError(errorMessage(err)); }
  };

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="panel">
        <div className="panel-head">
          <div>
            <div className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <MailCheck size={16} /> Automated Monthly Reports
            </div>
            <div className="panel-subtitle">Generates PDF report cards and delivers strictly to verified guardian emails after approval</div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <input className="input" type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
            <button type="button" className="btn btn-primary btn-sm" onClick={handleGenerate}>Generate Draft</button>
          </div>
        </div>
        <div style={{ padding: 14, display: 'grid', gap: 10 }}>
          {msg && <div style={{ fontSize: 12, color: '#047857' }}>{msg}</div>}
          {error && <div style={{ fontSize: 12, color: '#b91c1c' }}>{error}</div>}
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', fontSize: 13 }}>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Enable monthly schedule
            </label>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              Day of month:
              <input className="input" type="number" min={1} max={28} value={dayOfMonth} onChange={(e) => setDayOfMonth(Number(e.target.value))} style={{ width: 64 }} />
            </label>
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleSaveSchedule}>Save Schedule</button>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><div className="panel-title">Report Batches ({batches.length})</div></div>
        <div className="table-scroll" style={{ maxHeight: 260 }}>
          <table className="data-table">
            <thead><tr><th>Month</th><th>Status</th><th>Created</th><th>Actions</th></tr></thead>
            <tbody>
              {batches.length === 0 ? (
                <tr><td colSpan={4} className="muted" style={{ textAlign: 'center', padding: 14 }}>No report batches yet.</td></tr>
              ) : batches.map((b) => (
                <tr key={b.id}>
                  <td><strong>{b.report_month}</strong></td>
                  <td>{b.status}</td>
                  <td>{b.created_at}</td>
                  <td style={{ display: 'flex', gap: 6 }}>
                    {b.status === 'DRAFT' && (
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => api('PUT', `/api/monthly-reports/batches/${b.id}/approve`).then(() => { setMsg('Batch approved.'); load(); }).catch((e) => setError(errorMessage(e)))}>
                        <CheckCircle2 size={13} /> Approve
                      </button>
                    )}
                    {b.status === 'APPROVED' && (
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => api<{ queued: number; skipped_unverified: number }>('POST', `/api/monthly-reports/batches/${b.id}/distribute`).then((r) => { setMsg(`Queued ${r.queued}, skipped ${r.skipped_unverified} unverified.`); load(); }).catch((e) => setError(errorMessage(e)))}>
                        <Send size={13} /> Distribute
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head">
          <div className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={16} /> Guardian Email Ownership Verification
          </div>
        </div>
        <div style={{ padding: 14, display: 'grid', gap: 10 }}>
          <form onSubmit={handleRequestVerify} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <select className="input" value={studentId} onChange={(e) => setStudentId(e.target.value)} required style={{ minWidth: 180 }}>
              <option value="">Select Student</option>
              {students.map((s) => <option key={s.id} value={s.id}>{s.roll_number} — {s.name}</option>)}
            </select>
            <input className="input" type="email" placeholder="guardian@example.com" value={guardianEmail} onChange={(e) => setGuardianEmail(e.target.value)} required style={{ minWidth: 210 }} />
            <button type="submit" className="btn btn-primary btn-sm">Send Verification</button>
          </form>
          {verifications.length > 0 && (
            <div className="table-scroll" style={{ maxHeight: 220 }}>
              <table className="data-table">
                <thead><tr><th>Student</th><th>Guardian Email</th><th>Status</th><th>Verified At</th></tr></thead>
                <tbody>
                  {verifications.map((v) => (
                    <tr key={v.id}>
                      <td>{v.student_name}</td>
                      <td>{v.guardian_email}</td>
                      <td>{v.status}</td>
                      <td>{v.verified_at || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
