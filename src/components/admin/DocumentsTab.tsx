import React, { useCallback, useEffect, useState } from 'react';
import { Bell, CheckCircle2, Download, FileText, History, Lock, Plus, Trash2, XCircle } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { DocumentRequirement, ManagedDocument, downloadPrivateDocument } from '../common/DocumentsPanel';

interface ComplianceRow {
  owner_id: string;
  name: string;
  email: string;
  identifier: string;
  missing: string[];
  rejected: string[];
  expired: string[];
  expiring_soon: string[];
  compliant: boolean;
}

interface ComplianceReport {
  owner_type: 'STUDENT' | 'FACULTY';
  required_count: number;
  total_owners: number;
  missing_total: number;
  expiring_or_expired_total: number;
  rows: ComplianceRow[];
}

interface AuditEntry {
  id: string;
  actor_role: string;
  action: string;
  reason: string | null;
  created_at: string;
}

export const DocumentsTab: React.FC = () => {
  const [ownerType, setOwnerType] = useState<'STUDENT' | 'FACULTY'>('STUDENT');
  const [requirements, setRequirements] = useState<DocumentRequirement[]>([]);
  const [storageBackend, setStorageBackend] = useState('PRIVATE_LOCAL');
  const [documents, setDocuments] = useState<ManagedDocument[]>([]);
  const [compliance, setCompliance] = useState<ComplianceReport | null>(null);
  const [auditLogs, setAuditLogs] = useState<{ docTitle: string; logs: AuditEntry[] } | null>(null);
  const [commentMap, setCommentMap] = useState<Record<string, string>>({});

  // New requirement form
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [category, setCategory] = useState('ADMISSION');
  const [isRequired, setIsRequired] = useState(true);
  const [expires, setExpires] = useState(false);
  const [retentionDays, setRetentionDays] = useState('');
  const [isSensitive, setIsSensitive] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [rRes, dRes, cRes] = await Promise.all([
        api<{ requirements: DocumentRequirement[]; storage_backend: string }>('GET', `/api/documents/requirements?owner_type=${ownerType}`),
        api<{ documents: ManagedDocument[] }>('GET', `/api/documents?owner_type=${ownerType}`),
        api<ComplianceReport>('GET', `/api/documents/compliance?owner_type=${ownerType}`),
      ]);
      setRequirements(rRes.requirements);
      setStorageBackend(rRes.storage_backend);
      setDocuments(dRes.documents);
      setCompliance(cRes);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [ownerType]);

  useEffect(() => {
    load();
  }, [load]);

  const handleAddReq = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMsg(null);
    try {
      await api('POST', '/api/documents/requirements', {
        owner_type: ownerType,
        code,
        name,
        category,
        is_required: isRequired,
        expires,
        retention_days: retentionDays ? Number(retentionDays) : null,
        is_sensitive: isSensitive,
        requires_consent: isSensitive || category === 'IDENTITY' || category === 'MEDICAL',
      });
      setCode('');
      setName('');
      setRetentionDays('');
      setMsg('Document requirement added.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const handleReview = async (docId: string, action: 'VERIFY' | 'REJECT') => {
    setError(null);
    setMsg(null);
    try {
      await api('PUT', `/api/documents/${docId}/review`, {
        action,
        comment: commentMap[docId] || '',
      });
      setMsg(`Document marked ${action === 'VERIFY' ? 'VERIFIED' : 'REJECTED'}.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const handleReminders = async () => {
    setError(null);
    setMsg(null);
    try {
      const res = await api<{ queued: number }>('POST', `/api/documents/send-reminders?owner_type=${ownerType}`);
      setMsg(`Queued ${res.queued} missing/expiring document reminder(s).`);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const openAudit = async (doc: ManagedDocument) => {
    try {
      const res = await api<{ logs: AuditEntry[] }>('GET', `/api/documents/${doc.id}/audit`);
      setAuditLogs({ docTitle: doc.title, logs: res.logs });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="panel">
        <div className="panel-head">
          <div>
            <div className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <FileText size={16} /> Document Management & Privacy Vault
            </div>
            <div className="panel-subtitle" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Lock size={12} /> Storage: <strong>{storageBackend}</strong> · Private, authenticated, audited downloads
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className={`btn btn-sm ${ownerType === 'STUDENT' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setOwnerType('STUDENT')}>Students</button>
            <button type="button" className={`btn btn-sm ${ownerType === 'FACULTY' ? 'btn-primary' : 'btn-secondary'}`} onClick={() => setOwnerType('FACULTY')}>Faculty</button>
          </div>
        </div>
        <div style={{ padding: 14, display: 'grid', gap: 12 }}>
          {msg && <div style={{ fontSize: 12, color: '#047857' }}>{msg}</div>}
          {error && <div style={{ fontSize: 12, color: '#b91c1c' }}>{error}</div>}

          <form onSubmit={handleAddReq} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: 8, alignItems: 'center' }}>
            <input className="input" placeholder="Code (e.g. AADHAAR)" value={code} onChange={(e) => setCode(e.target.value)} required />
            <input className="input" placeholder="Requirement Name" value={name} onChange={(e) => setName(e.target.value)} required />
            <select className="input" value={category} onChange={(e) => setCategory(e.target.value)}>
              {['ADMISSION', 'EMPLOYMENT', 'IDENTITY', 'MEDICAL', 'LEAVE', 'CONDONATION', 'OTHER'].map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
            <input className="input" type="number" min={1} placeholder="Retention days" value={retentionDays} onChange={(e) => setRetentionDays(e.target.value)} />
            <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 4 }}>
              <input type="checkbox" checked={isRequired} onChange={(e) => setIsRequired(e.target.checked)} /> Required
            </label>
            <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 4 }}>
              <input type="checkbox" checked={expires} onChange={(e) => setExpires(e.target.checked)} /> Expires
            </label>
            <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 4 }}>
              <input type="checkbox" checked={isSensitive} onChange={(e) => setIsSensitive(e.target.checked)} /> Sensitive
            </label>
            <button type="submit" className="btn btn-primary btn-sm">
              <Plus size={14} /> Add Rule
            </button>
          </form>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {requirements.map((r) => (
              <span key={r.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '4px 10px', border: '1px solid var(--border-subtle)', borderRadius: 999, fontSize: 12 }}>
                {r.is_sensitive ? <Lock size={11} /> : null}
                <strong>{r.name}</strong> ({r.category}){r.is_required ? ' · Req' : ''}
                <button
                  type="button"
                  style={{ border: 'none', background: 'transparent', cursor: 'pointer', padding: 0, display: 'flex' }}
                  onClick={() => api('DELETE', `/api/documents/requirements/${r.id}`).then(load).catch((err) => setError(errorMessage(err)))}
                  title="Delete requirement"
                >
                  <Trash2 size={12} />
                </button>
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Verification Queue */}
      <div className="panel">
        <div className="panel-head">
          <div className="panel-title">Uploaded {ownerType === 'STUDENT' ? 'Student' : 'Faculty'} Documents ({documents.length})</div>
        </div>
        <div className="table-scroll" style={{ maxHeight: 340 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Owner</th>
                <th>Document</th>
                <th>Category</th>
                <th>Status</th>
                <th>Review / Actions</th>
              </tr>
            </thead>
            <tbody>
              {documents.length === 0 ? (
                <tr><td colSpan={5} className="muted" style={{ textAlign: 'center', padding: 16 }}>No documents uploaded yet.</td></tr>
              ) : documents.map((d) => (
                <tr key={d.id}>
                  <td>{d.owner_name || d.owner_id}</td>
                  <td>
                    <div style={{ fontWeight: 600, fontSize: 13 }}>{d.title} (v{d.version})</div>
                    <div className="muted" style={{ fontSize: 11 }}>{d.file_name} {d.is_sensitive ? '· Sensitive' : ''} {d.expires_at ? `· Exp ${d.expires_at}` : ''}</div>
                  </td>
                  <td>{d.category}</td>
                  <td>{d.status}</td>
                  <td>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                      <input
                        className="input"
                        style={{ width: 130, padding: '3px 6px', fontSize: 11 }}
                        placeholder="Comment"
                        value={commentMap[d.id] || ''}
                        onChange={(e) => setCommentMap((m) => ({ ...m, [d.id]: e.target.value }))}
                      />
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleReview(d.id, 'VERIFY')} title="Verify">
                        <CheckCircle2 size={13} />
                      </button>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleReview(d.id, 'REJECT')} title="Reject">
                        <XCircle size={13} />
                      </button>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => downloadPrivateDocument(d.id, d.file_name).catch((err) => setError(errorMessage(err)))} title="Download">
                        <Download size={13} />
                      </button>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => openAudit(d)} title="Access audit log">
                        <History size={13} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Compliance Report */}
      {compliance && (
        <div className="panel">
          <div className="panel-head">
            <div>
              <div className="panel-title">Bulk Compliance Report ({compliance.owner_type})</div>
              <div className="panel-subtitle">
                {compliance.missing_total} missing · {compliance.expiring_or_expired_total} expiring/expired across {compliance.total_owners} records
              </div>
            </div>
            <button type="button" className="btn btn-primary btn-sm" onClick={handleReminders}>
              <Bell size={14} /> Send Reminders
            </button>
          </div>
          <div className="table-scroll" style={{ maxHeight: 300 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Name</th>
                  <th>Missing</th>
                  <th>Rejected</th>
                  <th>Expiring / Expired</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {compliance.rows.map((r) => (
                  <tr key={r.owner_id}>
                    <td>{r.identifier}</td>
                    <td>{r.name}</td>
                    <td>{r.missing.join(', ') || '—'}</td>
                    <td>{r.rejected.join(', ') || '—'}</td>
                    <td>{[...r.expired, ...r.expiring_soon].join(', ') || '—'}</td>
                    <td>{r.compliant ? 'Compliant' : 'Action Needed'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {auditLogs && (
        <div className="panel">
          <div className="panel-head">
            <div className="panel-title">Access Audit History — {auditLogs.docTitle}</div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAuditLogs(null)}>Close</button>
          </div>
          <div style={{ padding: 12, display: 'grid', gap: 6 }}>
            {auditLogs.logs.map((l) => (
              <div key={l.id} style={{ fontSize: 12, display: 'flex', justifyContent: 'space-between', borderBottom: '1px solid var(--border-subtle)', paddingBottom: 4 }}>
                <span><strong>{l.action}</strong> by {l.actor_role} {l.reason ? `— ${l.reason}` : ''}</span>
                <span className="muted">{l.created_at}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
