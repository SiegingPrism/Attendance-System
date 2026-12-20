import React, { useCallback, useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

interface StudentExamEntry {
  exam: { id: string; name: string; exam_type: string; status: string };
  conducted: number;
  attended_credit: number;
  display_pct: number | null;
  classes_needed: number;
  decision: string;
  reason: string | null;
}

interface StudentCondonation {
  id: string;
  exam_name: string | null;
  reason: string;
  status: string;
}

export const StudentEligibilityCard: React.FC = () => {
  const [exams, setExams] = useState<StudentExamEntry[]>([]);
  const [requests, setRequests] = useState<StudentCondonation[]>([]);
  const [examId, setExamId] = useState('');
  const [reason, setReason] = useState('');
  const [docName, setDocName] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [eRes, cRes] = await Promise.all([
        api<{ exams: StudentExamEntry[] }>('GET', '/api/exams/student-overview'),
        api<{ requests: StudentCondonation[] }>('GET', '/api/condonations'),
      ]);
      setExams(eRes.exams);
      setRequests(cRes.requests);
    } catch {
      // Quietly omit
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (exams.length === 0 && requests.length === 0) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reason.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await api('POST', '/api/condonations', {
        exam_id: examId || null,
        reason: reason.trim(),
        document_name: docName.trim() || null,
      });
      setReason('');
      setDocName('');
      setMsg('Condonation request submitted.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="card" style={{ marginTop: '1.25rem', padding: '1rem 1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: '0.75rem' }}>
        <ShieldCheck size={17} color="var(--blue-600)" />
        <strong style={{ fontSize: '0.95rem', color: 'var(--gray-900)' }}>Exam Eligibility &amp; Condonation</strong>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.625rem', marginBottom: '0.875rem' }}>
        {exams.map((entry) => (
          <div key={entry.exam.id} style={{ border: '1px solid var(--gray-200)', borderRadius: 'var(--r-md)', padding: '0.625rem 0.75rem', fontSize: '0.78rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong>{entry.exam.name}</strong>
              <span className={`badge ${entry.decision === 'ELIGIBLE' || entry.decision === 'CONDONED' ? 'badge-success' : entry.decision === 'DETAINED' ? 'badge-danger' : 'badge-warning'}`}>
                {entry.decision.replace('_', ' ')}
              </span>
            </div>
            <div style={{ color: 'var(--gray-600)', marginTop: 3 }}>
              {entry.display_pct === null ? 'No records' : `${entry.display_pct}% (${entry.attended_credit}/${entry.conducted})`}
              {entry.classes_needed > 0 ? ` · Attend ${entry.classes_needed} more` : ''}
            </div>
          </div>
        ))}
      </div>

      {exams.some((e) => e.decision === 'SHORTAGE' || e.decision === 'PENDING_REVIEW') && (
        <form onSubmit={(e) => void submit(e)} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 6, marginBottom: '0.75rem' }}>
          <select className="form-input form-input-sm" value={examId} onChange={(e) => setExamId(e.target.value)}>
            <option value="">General / All Exams</option>
            {exams.map((entry) => <option key={entry.exam.id} value={entry.exam.id}>{entry.exam.name}</option>)}
          </select>
          <input className="form-input form-input-sm" placeholder="Reason for condonation..." value={reason} onChange={(e) => setReason(e.target.value)} required />
          <input className="form-input form-input-sm" placeholder="Supporting document name" value={docName} onChange={(e) => setDocName(e.target.value)} />
          <button type="submit" className="btn btn-primary btn-sm">Apply Condonation</button>
        </form>
      )}

      {error && <div style={{ color: 'var(--red-600)', fontSize: '0.75rem', marginBottom: 6 }}>{error}</div>}
      {msg && <div style={{ color: 'var(--green-600)', fontSize: '0.75rem', marginBottom: 6 }}>{msg}</div>}

      {requests.length > 0 && (
        <div style={{ fontSize: '0.75rem' }}>
          <strong>My Applications</strong>
          {requests.map((r) => (
            <div key={r.id} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid var(--gray-100)' }}>
              <span>{r.exam_name || 'General'}: {r.reason}</span>
              <span className="badge badge-info">{r.status}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
