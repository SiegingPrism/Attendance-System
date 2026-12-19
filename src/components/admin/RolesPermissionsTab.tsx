import React, { useCallback, useEffect, useState } from 'react';
import { KeyRound, Plus, Shield, Trash2, UserPlus } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import type { CustomRole } from '../../types';

interface PermissionItem {
  key: string;
  label: string;
  category: string;
}

interface RolePreset {
  name: string;
  description: string;
  base_role: 'ADMIN' | 'FACULTY' | 'STUDENT';
  permissions: string[];
}

interface MemberRow {
  id: string;
  user_id: string;
  role: string;
  custom_role_id?: string | null;
  custom_role_name?: string | null;
  department_id?: string | null;
  status: 'ACTIVE' | 'SUSPENDED';
  name: string;
  email: string;
}

interface InviteRow {
  id: string;
  code: string;
  role: string;
  custom_role_name?: string | null;
  expires_at: string;
  max_uses: number;
  uses_count: number;
}

interface RoleAuditRow {
  id: string;
  actor_name: string;
  actor_role: string;
  action: string;
  reason?: string | null;
  created_at: string;
}

interface RolesPayload {
  roles: CustomRole[];
  catalog: PermissionItem[];
  presets: RolePreset[];
  members: MemberRow[];
  invites: InviteRow[];
  audit_logs?: RoleAuditRow[];
}

export const RolesPermissionsTab: React.FC = () => {
  const { departments } = useAttendance();
  const [data, setData] = useState<RolesPayload | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const [roleName, setRoleName] = useState('');
  const [roleDesc, setRoleDesc] = useState('');
  const [baseRole, setBaseRole] = useState<'ADMIN' | 'FACULTY' | 'STUDENT'>('ADMIN');
  const [selectedPerms, setSelectedPerms] = useState<string[]>([]);

  const [memberEmail, setMemberEmail] = useState('');
  const [memberRole, setMemberRole] = useState<'ADMIN' | 'FACULTY' | 'STUDENT'>('FACULTY');
  const [memberCustomRoleId, setMemberCustomRoleId] = useState('');
  const [memberDeptId, setMemberDeptId] = useState('');

  const [inviteRole, setInviteRole] = useState<'ADMIN' | 'FACULTY' | 'STUDENT'>('FACULTY');
  const [inviteCustomRoleId, setInviteCustomRoleId] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      const res = await api<RolesPayload>('GET', '/api/roles');
      setData(res);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const togglePerm = (key: string) => {
    setSelectedPerms((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const applyPreset = (p: RolePreset) => {
    setRoleName(p.name);
    setRoleDesc(p.description);
    setBaseRole(p.base_role);
    setSelectedPerms([...p.permissions]);
  };

  const handleCreateRole = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api('POST', '/api/roles', {
        name: roleName.trim(),
        description: roleDesc.trim(),
        base_role: baseRole,
        permissions: selectedPerms,
      });
      setRoleName('');
      setRoleDesc('');
      setSelectedPerms([]);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteRole = async (roleId: string) => {
    setBusy(true);
    setError('');
    try {
      await api('DELETE', `/api/roles/${roleId}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAssignUserRole = async (userId: string, customRoleId: string, departmentId?: string | null) => {
    setBusy(true);
    setError('');
    try {
      await api('POST', '/api/roles/assign', {
        user_id: userId,
        custom_role_id: customRoleId || null,
        department_id: departmentId || null,
      });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api('POST', '/api/memberships', {
        email: memberEmail.trim(),
        role: memberRole,
        custom_role_id: memberCustomRoleId || null,
        department_id: memberDeptId || null,
      });
      setMemberEmail('');
      setMemberDeptId('');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCreateInvite = async () => {
    setBusy(true);
    setError('');
    try {
      await api('POST', '/api/invites', {
        role: inviteRole,
        custom_role_id: inviteCustomRoleId || null,
        expires_days: 14,
        max_uses: 25,
      });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRevokeInvite = async (inviteId: string) => {
    setBusy(true);
    setError('');
    try {
      await api('DELETE', `/api/invites/${inviteId}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleToggleMemberStatus = async (membershipId: string, nextStatus: 'ACTIVE' | 'SUSPENDED') => {
    setBusy(true);
    setError('');
    try {
      await api('PATCH', `/api/memberships/${membershipId}`, { status: nextStatus });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {error && (
        <div style={{ padding: '0.75rem 1rem', borderRadius: 8, background: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', fontSize: '0.875rem' }}>
          {error}
        </div>
      )}

      {/* Custom Role Builder */}
      <div className="card" style={{ padding: '1.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Shield size={18} color="var(--blue-600)" />
            <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Custom Roles &amp; Permissions</h3>
          </div>
          <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
            {(data?.presets ?? []).map((p) => (
              <button key={p.name} type="button" className="btn btn-secondary" style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem' }} onClick={() => applyPreset(p)}>
                Preset: {p.name}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={(e) => void handleCreateRole(e)} style={{ display: 'grid', gap: '0.85rem' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.75rem' }}>
            <input required placeholder="Role Name (e.g. Auditor, HOD)" value={roleName} onChange={(e) => setRoleName(e.target.value)} className="input" />
            <input placeholder="Description (optional)" value={roleDesc} onChange={(e) => setRoleDesc(e.target.value)} className="input" />
            <select value={baseRole} onChange={(e) => setBaseRole(e.target.value as 'ADMIN' | 'FACULTY' | 'STUDENT')} className="input">
              <option value="ADMIN">Base: Admin Portal</option>
              <option value="FACULTY">Base: Faculty Console</option>
              <option value="STUDENT">Base: Student Portal</option>
            </select>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: '0.45rem' }}>
            {(data?.catalog ?? []).map((perm) => (
              <label key={perm.key} style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.8125rem', cursor: 'pointer' }}>
                <input type="checkbox" checked={selectedPerms.includes(perm.key)} onChange={() => togglePerm(perm.key)} />
                <span>{perm.label}</span>
              </label>
            ))}
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              <Plus size={14} /> Create Custom Role
            </button>
          </div>
        </form>

        {(data?.roles ?? []).length > 0 && (
          <div style={{ marginTop: '1rem', display: 'grid', gap: '0.5rem' }}>
            {(data?.roles ?? []).map((r) => (
              <div key={r.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', border: '1px solid var(--border)', borderRadius: 8 }}>
                <div>
                  <div style={{ fontWeight: 600, fontSize: '0.875rem' }}>{r.name} <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>({r.base_role})</span></div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>{r.permissions.join(', ') || 'No permissions'}</div>
                </div>
                <button type="button" className="btn btn-secondary" style={{ padding: '0.3rem 0.5rem', color: '#b91c1c' }} disabled={busy} onClick={() => void handleDeleteRole(r.id)}>
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Multi-Institution Members & Role Assignment */}
      <div className="card" style={{ padding: '1.25rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.85rem' }}>
          <UserPlus size={18} color="var(--blue-600)" />
          <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Institution Members &amp; Role Assignment</h3>
        </div>
        <form onSubmit={(e) => void handleAddMember(e)} style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr 1fr auto', gap: '0.5rem', marginBottom: '1rem' }}>
          <input required type="email" placeholder="Existing user email to add to workspace" value={memberEmail} onChange={(e) => setMemberEmail(e.target.value)} className="input" />
          <select value={memberRole} onChange={(e) => setMemberRole(e.target.value as 'ADMIN' | 'FACULTY' | 'STUDENT')} className="input">
            <option value="FACULTY">Faculty</option>
            <option value="ADMIN">Admin</option>
            <option value="STUDENT">Student</option>
          </select>
          <select value={memberCustomRoleId} onChange={(e) => setMemberCustomRoleId(e.target.value)} className="input">
            <option value="">Default Role</option>
            {(data?.roles ?? []).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </select>
          <select value={memberDeptId} onChange={(e) => setMemberDeptId(e.target.value)} className="input" aria-label="Department scope for new member">
            <option value="">Institution-wide</option>
            {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <button type="submit" className="btn btn-primary" disabled={busy}>Add Member</button>
        </form>

        <div className="table-scroll" style={{ maxHeight: 520 }}>
          <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8125rem' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)', textAlign: 'left', color: 'var(--text-muted)' }}>
                <th style={{ padding: '0.5rem' }}>User</th>
                <th style={{ padding: '0.5rem' }}>Email</th>
                <th style={{ padding: '0.5rem' }}>Base Role</th>
                <th style={{ padding: '0.5rem' }}>Custom Role</th>
                <th style={{ padding: '0.5rem' }}>Department Scope</th>
                <th style={{ padding: '0.5rem' }}>Status</th>
                <th style={{ padding: '0.5rem', textAlign: 'right' }}>Access</th>
              </tr>
            </thead>
            <tbody>
              {(data?.members ?? []).map((m) => (
                <tr key={m.id} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '0.5rem', fontWeight: 600 }}>{m.name}</td>
                  <td style={{ padding: '0.5rem' }}>{m.email}</td>
                  <td style={{ padding: '0.5rem' }}>{m.role}</td>
                  <td style={{ padding: '0.5rem' }}>
                    <select
                      className="input"
                      style={{ padding: '0.25rem 0.5rem', fontSize: '0.75rem' }}
                      value={m.custom_role_id ?? ''}
                      disabled={busy}
                      onChange={(e) => void handleAssignUserRole(m.user_id, e.target.value, m.department_id ?? '')}
                    >
                      <option value="">Standard ({m.role})</option>
                      {(data?.roles ?? []).map((r) => (
                        <option key={r.id} value={r.id}>{r.name}</option>
                      ))}
                    </select>
                  </td>
                  <td style={{ padding: '0.5rem' }}>
                    <select
                      className="input"
                      style={{ padding: '0.25rem 0.5rem', fontSize: '0.75rem' }}
                      aria-label={`Department scope for ${m.name}`}
                      value={m.department_id ?? ''}
                      disabled={busy}
                      onChange={(e) => void handleAssignUserRole(m.user_id, m.custom_role_id ?? '', e.target.value)}
                    >
                      <option value="">Institution-wide</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>{d.name}</option>
                      ))}
                    </select>
                  </td>
                  <td style={{ padding: '0.5rem' }}>
                    <span style={{
                      padding: '0.15rem 0.45rem', borderRadius: 999, fontSize: '0.7rem', fontWeight: 600,
                      background: m.status === 'ACTIVE' ? '#dcfce7' : '#fee2e2',
                      color: m.status === 'ACTIVE' ? '#166534' : '#991b1b',
                    }}>
                      {m.status}
                    </span>
                  </td>
                  <td style={{ padding: '0.5rem', textAlign: 'right' }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ padding: '0.2rem 0.5rem', fontSize: '0.72rem', color: m.status === 'ACTIVE' ? '#b91c1c' : '#166534' }}
                      disabled={busy}
                      onClick={() => void handleToggleMemberStatus(m.id, m.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE')}
                    >
                      {m.status === 'ACTIVE' ? 'Suspend' : 'Activate'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Invitation Codes */}
      <div className="card" style={{ padding: '1.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '0.85rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <KeyRound size={18} color="var(--blue-600)" />
            <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Institution Invitation Codes</h3>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
            <select value={inviteRole} onChange={(e) => setInviteRole(e.target.value as 'ADMIN' | 'FACULTY' | 'STUDENT')} className="input" style={{ padding: '0.35rem 0.5rem', fontSize: '0.8rem' }}>
              <option value="FACULTY">Faculty</option>
              <option value="ADMIN">Admin</option>
              <option value="STUDENT">Student</option>
            </select>
            <select value={inviteCustomRoleId} onChange={(e) => setInviteCustomRoleId(e.target.value)} className="input" style={{ padding: '0.35rem 0.5rem', fontSize: '0.8rem' }}>
              <option value="">Default Role</option>
              {(data?.roles ?? []).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void handleCreateInvite()}>
              Generate Invite
            </button>
          </div>
        </div>
        <div style={{ display: 'grid', gap: '0.45rem' }}>
          {(data?.invites ?? []).map((inv) => (
            <div key={inv.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.55rem 0.75rem', border: '1px solid var(--border)', borderRadius: 8, fontSize: '0.8125rem' }}>
              <div>
                <code>{inv.code}</code> · {inv.custom_role_name || inv.role} · Uses: {inv.uses_count}/{inv.max_uses} · Expires {inv.expires_at.slice(0, 10)}
              </div>
              <button type="button" className="btn btn-secondary" style={{ padding: '0.25rem 0.5rem', color: '#b91c1c' }} disabled={busy} onClick={() => void handleRevokeInvite(inv.id)}>
                Revoke
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Role & Membership Audit History */}
      {(data?.audit_logs ?? []).length > 0 && (
        <div className="card" style={{ padding: '1.25rem', overflowX: 'auto' }}>
          <h3 style={{ margin: '0 0 0.75rem', fontSize: '1rem', fontWeight: 700 }}>Role &amp; Access Audit History</h3>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8rem' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)', textAlign: 'left', color: 'var(--text-muted)' }}>
                <th style={{ padding: '0.45rem' }}>Time</th>
                <th style={{ padding: '0.45rem' }}>Actor</th>
                <th style={{ padding: '0.45rem' }}>Event</th>
                <th style={{ padding: '0.45rem' }}>Details</th>
              </tr>
            </thead>
            <tbody>
              {(data?.audit_logs ?? []).slice(0, 20).map((log) => (
                <tr key={log.id} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '0.45rem', whiteSpace: 'nowrap' }}>{new Date(log.created_at).toLocaleString()}</td>
                  <td style={{ padding: '0.45rem' }}>{log.actor_name}</td>
                  <td style={{ padding: '0.45rem', fontWeight: 600 }}>{log.action}</td>
                  <td style={{ padding: '0.45rem', color: 'var(--text-secondary)' }}>{log.reason ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
