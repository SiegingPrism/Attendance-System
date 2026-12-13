import React, { useEffect, useState } from 'react';
import { api, errorMessage } from '../api/client';
import { ArrowLeft, Bell, BookOpen, CheckCircle2, KeyRound, ShieldCheck, AlertTriangle } from 'lucide-react';

interface ParentSummary {
  student: {
    id: string;
    name: string;
    roll_number: string;
    enrollment_number: string;
    semester: number;
    division: string;
  };
  overall: {
    attended: number;
    conducted: number;
    percentage: number;
    threshold_pct: number;
  };
  subjects: Array<{
    subject_code: string;
    subject_name: string;
    attended: number;
    conducted: number;
    percentage: number;
  }>;
  recent_records: Array<{
    id: string;
    status: string;
    marked_at: string;
    subject_name?: string;
    subject_code?: string;
  }>;
  alerts: Array<{
    id: string;
    subject: string;
    body: string;
    created_at: string;
  }>;
  announcements: Array<{
    id: string;
    title: string;
    content: string;
    date: string;
    category: string;
  }>;
}

function initialTokenFromHash(): string {
  const hash = window.location.hash || '';
  const qIdx = hash.indexOf('?');
  if (qIdx === -1) return '';
  return new URLSearchParams(hash.slice(qIdx + 1)).get('token') ?? '';
}

export const ParentPortalPage: React.FC<{ onBack: () => void }> = ({ onBack }) => {
  const [token, setToken] = useState<string>(() => initialTokenFromHash());
  const [summary, setSummary] = useState<ParentSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = async (tok: string) => {
    const clean = tok.trim();
    if (!clean) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api<ParentSummary>('GET', `/api/parent/summary?token=${encodeURIComponent(clean)}`);
      setSummary(res);
    } catch (err) {
      setSummary(null);
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const initial = initialTokenFromHash().trim();
    if (!initial) return;
    let cancelled = false;
    api<ParentSummary>('GET', `/api/parent/summary?token=${encodeURIComponent(initial)}`)
      .then((res) => {
        if (!cancelled) setSummary(res);
      })
      .catch((err) => {
        if (!cancelled) setError(errorMessage(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div style={{ minHeight: '100vh', background: 'var(--gray-50, #f8fafc)', padding: '1.5rem' }}>
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem', flexWrap: 'wrap', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldCheck size={24} color="var(--blue-600)" />
            <div>
              <h1 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 800 }}>AttendPulse Parent Portal</h1>
              <div style={{ fontSize: '0.8125rem', color: 'var(--gray-500)' }}>
                Read-only student attendance, warnings, and campus notices
              </div>
            </div>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onBack}>
            <ArrowLeft size={14} /> Back to Sign In
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void loadSummary(token);
          }}
          className="card"
          style={{ padding: '1rem', marginBottom: '1.25rem', display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}
        >
          <KeyRound size={16} color="var(--gray-500)" />
          <input
            type="text"
            className="form-input"
            style={{ flex: 1, minWidth: 220 }}
            placeholder="Paste parent access code (e.g. ap_...)"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            required
          />
          <button type="submit" className="btn btn-primary" disabled={loading}>
            {loading ? 'Loading…' : 'View Attendance'}
          </button>
        </form>

        {error && (
          <div className="alert alert-danger" style={{ marginBottom: '1rem' }}>
            <AlertTriangle size={16} style={{ flexShrink: 0 }} />
            <span>{error}</span>
          </div>
        )}

        {summary && (
          <div style={{ display: 'grid', gap: '1rem' }}>
            <div className="card" style={{ padding: '1.125rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                <div>
                  <h2 style={{ margin: 0, fontSize: '1.125rem', fontWeight: 700 }}>{summary.student.name}</h2>
                  <div style={{ fontSize: '0.8125rem', color: 'var(--gray-500)' }}>
                    Roll {summary.student.roll_number} · {summary.student.enrollment_number} · Sem {summary.student.semester} Div {summary.student.division}
                  </div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontSize: '1.75rem', fontWeight: 800, color: summary.overall.percentage < summary.overall.threshold_pct ? 'var(--red-600)' : 'var(--green-600)' }}>
                    {summary.overall.percentage}%
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)' }}>
                    {summary.overall.attended} / {summary.overall.conducted} lectures (min {summary.overall.threshold_pct}%)
                  </div>
                </div>
              </div>
            </div>

            {summary.alerts.length > 0 && (
              <div className="card" style={{ padding: '1rem' }}>
                <div style={{ fontWeight: 700, fontSize: '0.875rem', marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Bell size={15} color="var(--amber-600)" /> Recent Attendance Alerts
                </div>
                {summary.alerts.map((a) => (
                  <div key={a.id} className="alert alert-warning" style={{ marginBottom: 6, fontSize: '0.8125rem' }}>
                    <div>
                      <strong>{a.subject}</strong>
                      <div>{a.body}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="card" style={{ padding: '1rem' }}>
              <div style={{ fontWeight: 700, fontSize: '0.875rem', marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                <BookOpen size={15} color="var(--blue-600)" /> Subject Breakdown
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Code</th>
                      <th>Subject</th>
                      <th>Attended / Conducted</th>
                      <th>Percentage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.subjects.map((sub) => (
                      <tr key={sub.subject_code}>
                        <td style={{ fontWeight: 700 }}>{sub.subject_code}</td>
                        <td>{sub.subject_name}</td>
                        <td>{sub.attended} / {sub.conducted}</td>
                        <td style={{ fontWeight: 700, color: sub.percentage < summary.overall.threshold_pct ? 'var(--red-600)' : 'var(--green-600)' }}>
                          {sub.percentage}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {summary.announcements.length > 0 && (
              <div className="card" style={{ padding: '1rem' }}>
                <div style={{ fontWeight: 700, fontSize: '0.875rem', marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <CheckCircle2 size={15} color="var(--green-600)" /> Campus Notices
                </div>
                {summary.announcements.map((ann) => (
                  <div key={ann.id} style={{ padding: '0.5rem 0', borderBottom: '1px solid var(--border)' }}>
                    <div style={{ fontWeight: 600, fontSize: '0.875rem' }}>{ann.title}</div>
                    <div style={{ fontSize: '0.8rem', color: 'var(--gray-600)' }}>{ann.content}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
