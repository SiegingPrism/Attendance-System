import React, { useCallback, useEffect, useState } from 'react';
import { api, errorMessage } from '../api/client';
import { ArrowLeft, Bell, BookOpen, CheckCircle2, KeyRound, Plus, ShieldCheck, Trash2, AlertTriangle } from 'lucide-react';

interface ParentSummary {
  token?: string;
  institution?: {
    id?: string;
    name: string;
    institution_type: 'SCHOOL' | 'COLLEGE';
    primary_color?: string;
  };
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

interface TokenError {
  token: string;
  status: number;
  detail: string;
}

const STORAGE_KEY = 'attendpulse_parent_tokens_v1';

function readSavedTokens(): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((t): t is string => typeof t === 'string' && t.trim().length > 0) : [];
  } catch {
    return [];
  }
}

function initialTokenFromHash(): string {
  const hash = window.location.hash || '';
  const qIdx = hash.indexOf('?');
  if (qIdx === -1) return '';
  return new URLSearchParams(hash.slice(qIdx + 1)).get('token') ?? '';
}

export const ParentPortalPage: React.FC<{ onBack: () => void }> = ({ onBack }) => {
  const [tokens, setTokens] = useState<string[]>(() => {
    const fromHash = initialTokenFromHash().trim();
    const saved = readSavedTokens();
    return fromHash ? Array.from(new Set([fromHash, ...saved])) : saved;
  });
  const [inputToken, setInputToken] = useState('');
  const [children, setChildren] = useState<ParentSummary[]>([]);
  const [tokenErrors, setTokenErrors] = useState<TokenError[]>([]);
  const [selectedToken, setSelectedToken] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Clear ?token=... from the URL after initial import so removed links do not reappear on refresh.
  useEffect(() => {
    const hash = window.location.hash || '';
    const qIdx = hash.indexOf('?');
    if (qIdx === -1) return;
    const params = new URLSearchParams(hash.slice(qIdx + 1));
    if (!params.has('token')) return;
    params.delete('token');
    const rest = params.toString();
    const cleaned = `${hash.slice(0, qIdx)}${rest ? `?${rest}` : ''}`;
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}${cleaned}`);
  }, []);

  const loadChildren = useCallback(async (tokList: string[]) => {
    if (tokList.length === 0) {
      setChildren([]);
      setTokenErrors([]);
      setSelectedToken('');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await api<{ children: ParentSummary[]; errors: TokenError[] }>('POST', '/api/parent/multi-summary', { tokens: tokList });
      setChildren(res.children);
      setTokenErrors(res.errors);
      setSelectedToken((prev) => {
        if (prev && res.children.some((c) => c.token === prev)) return prev;
        return res.children[0]?.token ?? '';
      });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(tokens));
    } catch {
      // Ignore storage errors
    }
    void loadChildren(tokens);
  }, [tokens, loadChildren]);

  const handleAddToken = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = inputToken.trim();
    if (!cleaned) return;
    if (!tokens.includes(cleaned)) {
      setTokens((prev) => [...prev, cleaned]);
    }
    setInputToken('');
  };

  const handleRemoveToken = (tok: string) => {
    setTokens((prev) => prev.filter((t) => t !== tok));
  };

  const activeChild = children.find((c) => c.token === selectedToken) ?? children[0] ?? null;
  const isSchool = activeChild?.institution?.institution_type === 'SCHOOL';

  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg-body, #f8fafc)', padding: '1.5rem 1rem' }}>
      <div style={{ maxWidth: 960, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
            <ShieldCheck size={24} color="#2563eb" />
            <div>
              <h1 style={{ margin: 0, fontSize: '1.35rem', fontWeight: 800 }}>AttendPulse Parent Portal</h1>
              <p style={{ margin: 0, fontSize: '0.8125rem', color: 'var(--text-muted)' }}>
                Track attendance &amp; eligibility for one or more children across schools and colleges.
              </p>
            </div>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onBack}>
            <ArrowLeft size={14} /> Back to Sign In
          </button>
        </div>

        {/* Add Child Access Code */}
        <form onSubmit={handleAddToken} className="card" style={{ padding: '1rem 1.25rem', display: 'flex', gap: '0.6rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <KeyRound size={16} color="var(--text-muted)" />
          <input
            type="text"
            placeholder="Paste child access code (e.g. ap_...)"
            value={inputToken}
            onChange={(e) => setInputToken(e.target.value)}
            className="input"
            style={{ flex: 1, minWidth: 220 }}
          />
          <button type="submit" className="btn btn-primary" disabled={loading}>
            <Plus size={14} /> Link Child
          </button>
        </form>

        {error && (
          <div style={{ padding: '0.75rem 1rem', borderRadius: 8, background: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', fontSize: '0.875rem' }}>
            {error}
          </div>
        )}

        {/* Independent per-link errors (expired / suspended / invalid) */}
        {tokenErrors.length > 0 && (
          <div style={{ display: 'grid', gap: '0.5rem' }}>
            {tokenErrors.map((te) => (
              <div key={te.token} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.6rem 0.9rem', borderRadius: 8, background: '#fff7ed', border: '1px solid #fed7aa', fontSize: '0.8125rem', color: '#9a3412' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <AlertTriangle size={15} />
                  <span><code>{te.token.slice(0, 12)}…</code> — {te.detail}</span>
                </div>
                <button type="button" className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }} onClick={() => handleRemoveToken(te.token)}>
                  <Trash2 size={12} /> Remove
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Multi-child switcher */}
        {children.length > 0 && (
          <div style={{ display: 'flex', gap: '0.65rem', flexWrap: 'wrap' }}>
            {children.map((c) => {
              const isSelected = c.token === activeChild?.token;
              const eligible = c.overall.percentage >= c.overall.threshold_pct;
              return (
                <div
                  key={c.token}
                  role="button"
                  tabIndex={0}
                  onClick={() => setSelectedToken(c.token ?? '')}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setSelectedToken(c.token ?? ''); }}
                  className="card"
                  style={{
                    padding: '0.75rem 1rem',
                    cursor: 'pointer',
                    minWidth: 210,
                    border: isSelected ? '2px solid #2563eb' : '1px solid var(--border)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: '0.75rem',
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>{c.student.name}</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                      {c.institution?.name ?? 'Institution'} · {c.institution?.institution_type ?? 'COLLEGE'}
                    </div>
                    <div style={{ fontSize: '0.75rem', fontWeight: 600, color: eligible ? '#166534' : '#b91c1c', marginTop: '0.15rem' }}>
                      {c.overall.percentage}% ({eligible ? 'Eligible' : 'Below Threshold'})
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label={`Remove ${c.student.name}`}
                    className="btn btn-secondary"
                    style={{ padding: '0.25rem 0.4rem' }}
                    onClick={(e) => { e.stopPropagation(); if (c.token) handleRemoveToken(c.token); }}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              );
            })}
          </div>
        )}

        {activeChild ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            <div className="card" style={{ padding: '1.25rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 700 }}>{activeChild.student.name}</h2>
                <p style={{ margin: '0.2rem 0 0', fontSize: '0.8125rem', color: 'var(--text-muted)' }}>
                  {activeChild.institution?.name} · Roll {activeChild.student.roll_number} · {isSchool ? 'Grade' : 'Semester'} {activeChild.student.semester} · {isSchool ? 'Section' : 'Division'} {activeChild.student.division}
                </p>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div style={{ fontSize: '1.9rem', fontWeight: 800, color: activeChild.overall.percentage >= activeChild.overall.threshold_pct ? '#16a34a' : '#dc2626' }}>
                  {activeChild.overall.percentage}%
                </div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                  {activeChild.overall.attended}/{activeChild.overall.conducted} attended · Min {activeChild.overall.threshold_pct}%
                </div>
              </div>
            </div>

            {activeChild.alerts.length > 0 && (
              <div className="card" style={{ padding: '1rem 1.25rem' }}>
                <h3 style={{ margin: '0 0 0.65rem', fontSize: '0.95rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                  <Bell size={16} color="#dc2626" /> Attendance Alerts
                </h3>
                {activeChild.alerts.map((a) => (
                  <div key={a.id} style={{ padding: '0.5rem 0', borderTop: '1px solid var(--border)', fontSize: '0.8125rem' }}>
                    <strong>{a.subject}</strong> — {a.body}
                  </div>
                ))}
              </div>
            )}

            <div className="card" style={{ padding: '1rem 1.25rem' }}>
              <h3 style={{ margin: '0 0 0.75rem', fontSize: '0.95rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                <BookOpen size={16} color="#2563eb" /> Subject-wise Attendance
              </h3>
              {activeChild.subjects.length === 0 ? (
                <p style={{ margin: 0, fontSize: '0.8125rem', color: 'var(--text-muted)' }}>No attendance records yet.</p>
              ) : (
                <div style={{ display: 'grid', gap: '0.5rem' }}>
                  {activeChild.subjects.map((sub) => (
                    <div key={sub.subject_code} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.55rem 0.75rem', border: '1px solid var(--border)', borderRadius: 8, fontSize: '0.8125rem' }}>
                      <div>
                        <strong>{sub.subject_name}</strong> <span style={{ color: 'var(--text-muted)' }}>({sub.subject_code})</span>
                      </div>
                      <div style={{ fontWeight: 700, color: sub.percentage >= activeChild.overall.threshold_pct ? '#166534' : '#b91c1c' }}>
                        {sub.percentage}% ({sub.attended}/{sub.conducted})
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {activeChild.announcements.length > 0 && (
              <div className="card" style={{ padding: '1rem 1.25rem' }}>
                <h3 style={{ margin: '0 0 0.65rem', fontSize: '0.95rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                  <CheckCircle2 size={16} color="#16a34a" /> Recent Notices
                </h3>
                {activeChild.announcements.map((ann) => (
                  <div key={ann.id} style={{ padding: '0.5rem 0', borderTop: '1px solid var(--border)', fontSize: '0.8125rem' }}>
                    <strong>{ann.title}</strong> <span style={{ color: 'var(--text-muted)' }}>({ann.date})</span>
                    <div style={{ color: 'var(--text-secondary)', marginTop: 2 }}>{ann.content}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : (
          !loading && (
            <div className="card" style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
              Add a student parent access code above to view attendance and alerts.
            </div>
          )
        )}
      </div>
    </div>
  );
};
