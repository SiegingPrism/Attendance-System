import React, { useCallback, useEffect, useState } from 'react';
import {
  Building2, CheckCircle2, PauseCircle, Plus, RefreshCw,
  ShieldCheck, Users, GraduationCap, Activity, UserPlus,
} from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import type { Institution, InstitutionStatus, InstitutionType } from '../../types';

interface InstitutionOverviewRow extends Institution {
  students_count: number;
  faculty_count: number;
  classes_count: number;
  sessions_count: number;
  records_count: number;
  admins: Array<{ id: string; name: string; email: string; role: string }>;
}

interface AuditEntry {
  id: string;
  institution_id?: string;
  actor_name?: string;
  actor_role?: string;
  action: string;
  target_type?: string;
  target_id?: string;
  details?: string;
  created_at: string;
}

interface OverviewPayload {
  institutions: InstitutionOverviewRow[];
  totals: {
    institutions: number;
    active_institutions: number;
    students: number;
    faculty: number;
    records: number;
  };
  audit_logs: AuditEntry[];
}

export const SuperAdminDashboard: React.FC = () => {
  const [overview, setOverview] = useState<OverviewPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [instType, setInstType] = useState<InstitutionType>('COLLEGE');
  const [plan, setPlan] = useState('PROFESSIONAL');
  const [address, setAddress] = useState('');
  const [adminName, setAdminName] = useState('');
  const [adminEmail, setAdminEmail] = useState('');
  const [adminPassword, setAdminPassword] = useState('');

  const [adminModalInstId, setAdminModalInstId] = useState<string | null>(null);
  const [newAdminName, setNewAdminName] = useState('');
  const [newAdminEmail, setNewAdminEmail] = useState('');
  const [newAdminPassword, setNewAdminPassword] = useState('');

  const [totpSecret, setTotpSecret] = useState('');
  const [totpVerifyCode, setTotpVerifyCode] = useState('');
  const [totpMsg, setTotpMsg] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await api<OverviewPayload>('GET', '/api/super-admin/overview');
      setOverview(data);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusyId('create');
    try {
      await api('POST', '/api/super-admin/institutions', {
        name: name.trim(),
        code: code.trim().toUpperCase(),
        institution_type: instType,
        plan,
        address: address.trim(),
        admin_name: adminName.trim(),
        admin_email: adminEmail.trim(),
        admin_password: adminPassword,
      });
      setShowCreate(false);
      setName('');
      setCode('');
      setAddress('');
      setAdminName('');
      setAdminEmail('');
      setAdminPassword('');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleStatusChange = async (instId: string, status: InstitutionStatus) => {
    setBusyId(instId);
    setError('');
    try {
      await api('PATCH', `/api/super-admin/institutions/${instId}`, { status });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleTypeToggle = async (inst: InstitutionOverviewRow) => {
    const nextType: InstitutionType = inst.institution_type === 'SCHOOL' ? 'COLLEGE' : 'SCHOOL';
    setBusyId(inst.id);
    setError('');
    try {
      await api('PATCH', `/api/super-admin/institutions/${inst.id}`, { institution_type: nextType });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleAddAdmin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adminModalInstId) return;
    setBusyId(adminModalInstId);
    setError('');
    try {
      await api('POST', `/api/super-admin/institutions/${adminModalInstId}/admins`, {
        name: newAdminName.trim(),
        email: newAdminEmail.trim(),
        password: newAdminPassword,
      });
      setAdminModalInstId(null);
      setNewAdminName('');
      setNewAdminEmail('');
      setNewAdminPassword('');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const totals = overview?.totals ?? {
    institutions: 0,
    active_institutions: 0,
    students: 0,
    faculty: 0,
    records: 0,
  };

  return (
    <div style={{ maxWidth: 1320, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <ShieldCheck size={22} color="#7c3aed" />
            <h1 style={{ margin: 0, fontSize: '1.5rem', fontWeight: 700 }}>Platform Super Admin</h1>
          </div>
          <p style={{ margin: '0.25rem 0 0', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
            Manage multi-institution workspaces, School/College modes, administrators, and platform activity.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.75rem' }}>
          <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={15} />
            Refresh
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setShowCreate((v) => !v)}>
            <Plus size={15} />
            New Institution
          </button>
        </div>
      </div>

      {error && (
        <div style={{ padding: '0.75rem 1rem', borderRadius: 8, background: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', fontSize: '0.875rem' }}>
          {error}
        </div>
      )}

      <div className="card" style={{ padding: '1rem 1.25rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: '0.95rem' }}>Two-Factor Authentication (TOTP)</div>
          <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
            Protect your Super Admin account with an authenticator app.
          </div>
          {totpSecret && (
            <div style={{ marginTop: '0.4rem', fontSize: '0.8rem' }}>
              Secret key: <code>{totpSecret}</code>
            </div>
          )}
          {totpMsg && <div style={{ marginTop: '0.35rem', fontSize: '0.8rem', color: '#166534' }}>{totpMsg}</div>}
        </div>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
          {!totpSecret ? (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={async () => {
                setError('');
                setTotpMsg('');
                try {
                  const res = await api<{ secret: string }>('POST', '/api/auth/2fa/setup');
                  setTotpSecret(res.secret);
                } catch (err) {
                  setError(errorMessage(err));
                }
              }}
            >
              Setup 2FA
            </button>
          ) : (
            <>
              <input
                className="input"
                style={{ width: 130, padding: '0.35rem 0.5rem', fontSize: '0.8rem' }}
                placeholder="6-digit code"
                maxLength={6}
                value={totpVerifyCode}
                onChange={(e) => setTotpVerifyCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              />
              <button
                type="button"
                className="btn btn-primary"
                onClick={async () => {
                  setError('');
                  try {
                    await api('POST', '/api/auth/2fa/verify', { code: totpVerifyCode });
                    setTotpSecret('');
                    setTotpVerifyCode('');
                    setTotpMsg('Two-factor authentication is now enabled.');
                  } catch (err) {
                    setError(errorMessage(err));
                  }
                }}
              >
                Verify &amp; Enable
              </button>
            </>
          )}
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem' }}>
        {[
          { label: 'Institutions', value: `${totals.active_institutions} / ${totals.institutions}`, sub: 'Active workspaces', Icon: Building2 },
          { label: 'Platform Students', value: totals.students, sub: 'Across all institutions', Icon: GraduationCap },
          { label: 'Platform Staff', value: totals.faculty, sub: 'Teachers & professors', Icon: Users },
          { label: 'Attendance Records', value: totals.records, sub: 'Total marks logged', Icon: Activity },
        ].map(({ label, value, sub, Icon }) => (
          <div key={label} className="card" style={{ padding: '1rem 1.25rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
              <span style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--text-muted)', textTransform: 'uppercase' }}>{label}</span>
              <Icon size={16} color="var(--text-muted)" />
            </div>
            <div style={{ fontSize: '1.5rem', fontWeight: 700 }}>{value}</div>
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{sub}</div>
          </div>
        ))}
      </div>

      {showCreate && (
        <form onSubmit={(e) => void handleCreate(e)} className="card" style={{ padding: '1.25rem', display: 'grid', gap: '1rem' }}>
          <h2 style={{ margin: 0, fontSize: '1.05rem', fontWeight: 700 }}>Create Institution &amp; Initial Admin</h2>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.75rem' }}>
            <input required placeholder="Institution Name" value={name} onChange={(e) => setName(e.target.value)} className="input" />
            <input required placeholder="Code (e.g. STXAVIER)" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} className="input" />
            <select value={instType} onChange={(e) => setInstType(e.target.value as InstitutionType)} className="input">
              <option value="COLLEGE">College Mode (Semesters / Divisions)</option>
              <option value="SCHOOL">School Mode (Grades / Sections)</option>
            </select>
            <select value={plan} onChange={(e) => setPlan(e.target.value)} className="input">
              <option value="STARTER">Starter</option>
              <option value="PROFESSIONAL">Professional</option>
              <option value="ENTERPRISE">Enterprise</option>
            </select>
            <input placeholder="Address (optional)" value={address} onChange={(e) => setAddress(e.target.value)} className="input" />
            <input required placeholder="Admin Name" value={adminName} onChange={(e) => setAdminName(e.target.value)} className="input" />
            <input required type="email" placeholder="Admin Email" value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} className="input" />
            <input required minLength={6} type="password" placeholder="Admin Password" value={adminPassword} onChange={(e) => setAdminPassword(e.target.value)} className="input" />
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
            <button type="button" className="btn btn-secondary" onClick={() => setShowCreate(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={busyId === 'create'}>
              {busyId === 'create' ? 'Creating…' : 'Create Institution'}
            </button>
          </div>
        </form>
      )}

      <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
        <h2 style={{ margin: '0 0 1rem', fontSize: '1.05rem', fontWeight: 700 }}>Institutions</h2>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.875rem' }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border)', textAlign: 'left', color: 'var(--text-muted)' }}>
              <th style={{ padding: '0.6rem' }}>Institution</th>
              <th style={{ padding: '0.6rem' }}>Code</th>
              <th style={{ padding: '0.6rem' }}>Mode</th>
              <th style={{ padding: '0.6rem' }}>Plan</th>
              <th style={{ padding: '0.6rem' }}>Status</th>
              <th style={{ padding: '0.6rem' }}>Usage</th>
              <th style={{ padding: '0.6rem' }}>Admins</th>
              <th style={{ padding: '0.6rem', textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {(overview?.institutions ?? []).map((inst) => (
              <tr key={inst.id} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '0.65rem 0.6rem', fontWeight: 600 }}>
                  <div>{inst.name}</div>
                  {inst.address && <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 400 }}>{inst.address}</div>}
                </td>
                <td style={{ padding: '0.65rem 0.6rem' }}><code>{inst.code}</code></td>
                <td style={{ padding: '0.65rem 0.6rem' }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: '0.25rem 0.55rem', fontSize: '0.75rem' }}
                    disabled={busyId === inst.id}
                    onClick={() => void handleTypeToggle(inst)}
                    title="Toggle School / College mode"
                  >
                    {inst.institution_type}
                  </button>
                </td>
                <td style={{ padding: '0.65rem 0.6rem' }}>{inst.plan ?? 'STARTER'}</td>
                <td style={{ padding: '0.65rem 0.6rem' }}>
                  <span
                    style={{
                      padding: '0.2rem 0.55rem',
                      borderRadius: 999,
                      fontSize: '0.75rem',
                      fontWeight: 600,
                      background: inst.status === 'ACTIVE' ? '#dcfce7' : inst.status === 'SUSPENDED' ? '#fee2e2' : '#fef3c7',
                      color: inst.status === 'ACTIVE' ? '#166534' : inst.status === 'SUSPENDED' ? '#991b1b' : '#92400e',
                    }}
                  >
                    {inst.status}
                  </span>
                </td>
                <td style={{ padding: '0.65rem 0.6rem', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                  {inst.students_count} students · {inst.faculty_count} staff · {inst.records_count} marks
                </td>
                <td style={{ padding: '0.65rem 0.6rem', fontSize: '0.8rem' }}>
                  {inst.admins.map((a) => a.email).join(', ') || '—'}
                </td>
                <td style={{ padding: '0.65rem 0.6rem', textAlign: 'right' }}>
                  <div style={{ display: 'inline-flex', gap: '0.4rem' }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ padding: '0.3rem 0.6rem', fontSize: '0.75rem' }}
                      onClick={() => setAdminModalInstId(inst.id)}
                    >
                      <UserPlus size={13} />
                      Add Admin
                    </button>
                    {inst.id !== 'inst-default' && (
                      inst.status === 'ACTIVE' ? (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.75rem', color: '#b91c1c' }}
                          disabled={busyId === inst.id}
                          onClick={() => void handleStatusChange(inst.id, 'SUSPENDED')}
                        >
                          <PauseCircle size={13} />
                          Suspend
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.75rem' }}
                          disabled={busyId === inst.id}
                          onClick={() => void handleStatusChange(inst.id, 'ACTIVE')}
                        >
                          <CheckCircle2 size={13} />
                          Activate
                        </button>
                      )
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {adminModalInstId && (
        <form onSubmit={(e) => void handleAddAdmin(e)} className="card" style={{ padding: '1.25rem', display: 'grid', gap: '0.75rem' }}>
          <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Assign Institution Admin</h3>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.75rem' }}>
            <input required placeholder="Admin Name" value={newAdminName} onChange={(e) => setNewAdminName(e.target.value)} className="input" />
            <input required type="email" placeholder="Admin Email" value={newAdminEmail} onChange={(e) => setNewAdminEmail(e.target.value)} className="input" />
            <input required minLength={6} type="password" placeholder="Initial Password" value={newAdminPassword} onChange={(e) => setNewAdminPassword(e.target.value)} className="input" />
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
            <button type="button" className="btn btn-secondary" onClick={() => setAdminModalInstId(null)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={busyId === adminModalInstId}>Save Admin</button>
          </div>
        </form>
      )}

      <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
        <h2 style={{ margin: '0 0 1rem', fontSize: '1.05rem', fontWeight: 700 }}>Platform Audit Logs</h2>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8125rem' }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border)', textAlign: 'left', color: 'var(--text-muted)' }}>
              <th style={{ padding: '0.5rem' }}>Time</th>
              <th style={{ padding: '0.5rem' }}>Institution</th>
              <th style={{ padding: '0.5rem' }}>Actor</th>
              <th style={{ padding: '0.5rem' }}>Action</th>
              <th style={{ padding: '0.5rem' }}>Details</th>
            </tr>
          </thead>
          <tbody>
            {(overview?.audit_logs ?? []).slice(0, 25).map((log) => (
              <tr key={log.id} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '0.5rem', whiteSpace: 'nowrap' }}>{new Date(log.created_at).toLocaleString()}</td>
                <td style={{ padding: '0.5rem' }}><code>{log.institution_id ?? 'inst-default'}</code></td>
                <td style={{ padding: '0.5rem' }}>{log.actor_name ?? 'System'} ({log.actor_role ?? 'SYSTEM'})</td>
                <td style={{ padding: '0.5rem', fontWeight: 600 }}>{log.action}</td>
                <td style={{ padding: '0.5rem', color: 'var(--text-secondary)' }}>{log.details ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};
