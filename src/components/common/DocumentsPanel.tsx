import React, { useCallback, useEffect, useState } from 'react';
import { Download, FileText, Lock, ShieldCheck, Trash2, Upload } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

const API_BASE: string = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? '';

export interface DocumentRequirement {
  id: string;
  owner_type: 'STUDENT' | 'FACULTY';
  code: string;
  name: string;
  description: string;
  category: string;
  is_required: number;
  expires: number;
  retention_days: number | null;
  is_sensitive: number;
  requires_consent: number;
  max_size_mb: number;
}

export interface ManagedDocument {
  id: string;
  requirement_id: string | null;
  owner_type: 'STUDENT' | 'FACULTY';
  owner_id: string;
  owner_name?: string;
  category: string;
  title: string;
  file_name: string;
  mime_type: string;
  file_size: number;
  status: 'PENDING' | 'VERIFIED' | 'REJECTED' | 'EXPIRED';
  review_comment: string | null;
  expires_at: string | null;
  retention_until: string | null;
  consent_given: number;
  is_sensitive: number;
  version: number;
  created_at: string;
}

interface Props {
  ownerType: 'STUDENT' | 'FACULTY';
  ownerId: string;
  heading?: string;
}

export async function downloadPrivateDocument(docId: string, fileName: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/documents/${docId}/download`, {
    method: 'GET',
    credentials: 'include',
  });
  if (!res.ok) {
    throw new Error(`Download failed (${res.status}).`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const STATUS_STYLE: Record<string, React.CSSProperties> = {
  VERIFIED: { background: '#ecfdf5', color: '#047857' },
  PENDING: { background: '#fef3c7', color: '#92400e' },
  REJECTED: { background: '#fee2e2', color: '#b91c1c' },
  EXPIRED: { background: '#f3f4f6', color: '#374151' },
};

export const DocumentsPanel: React.FC<Props> = ({ ownerType, ownerId, heading = 'My Documents' }) => {
  const [requirements, setRequirements] = useState<DocumentRequirement[]>([]);
  const [documents, setDocuments] = useState<ManagedDocument[]>([]);
  const [reqId, setReqId] = useState('');
  const [category, setCategory] = useState(ownerType === 'STUDENT' ? 'ADMISSION' : 'EMPLOYMENT');
  const [title, setTitle] = useState('');
  const [expiresAt, setExpiresAt] = useState('');
  const [consentGiven, setConsentGiven] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [resubmitId, setResubmitId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [rRes, dRes] = await Promise.all([
        api<{ requirements: DocumentRequirement[] }>('GET', `/api/documents/requirements?owner_type=${ownerType}`),
        api<{ documents: ManagedDocument[] }>('GET', `/api/documents?owner_type=${ownerType}&owner_id=${ownerId}`),
      ]);
      setRequirements(rRes.requirements);
      setDocuments(dRes.documents);
    } catch {
      // quietly ignore
    }
  }, [ownerId, ownerType]);

  useEffect(() => {
    load();
  }, [load]);

  const selectedReq = requirements.find((r) => r.id === reqId);
  const needsConsent = Boolean(selectedReq?.requires_consent || selectedReq?.is_sensitive || category === 'IDENTITY' || category === 'MEDICAL');

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file || !title.trim()) return;
    if (needsConsent && !consentGiven) {
      setError('Please confirm privacy consent before uploading a sensitive document.');
      return;
    }
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('owner_type', ownerType);
      form.append('owner_id', ownerId);
      form.append('category', selectedReq?.category || category);
      form.append('title', title.trim());
      if (reqId) form.append('requirement_id', reqId);
      if (expiresAt) form.append('expires_at', expiresAt);
      form.append('consent_given', consentGiven ? 'true' : 'false');
      if (resubmitId) form.append('previous_document_id', resubmitId);

      const res = await fetch(`${API_BASE}/api/documents`, {
        method: 'POST',
        credentials: 'include',
        body: form,
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `Upload failed (${res.status})`);
      }
      setTitle('');
      setFile(null);
      setExpiresAt('');
      setConsentGiven(false);
      setResubmitId(null);
      setMsg('Document uploaded securely to private storage.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (doc: ManagedDocument) => {
    setError(null);
    setMsg(null);
    try {
      await api('DELETE', `/api/documents/${doc.id}`);
      setMsg(`Deleted "${doc.title}" and purged stored file bytes.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head">
        <div>
          <div className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <FileText size={16} />
            {heading}
          </div>
          <div className="panel-subtitle" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Lock size={12} /> Stored privately · authenticated & audited access only
          </div>
        </div>
      </div>
      <div style={{ padding: 14, display: 'grid', gap: 12 }}>
        <form onSubmit={handleUpload} style={{ display: 'grid', gap: 8 }}>
          {resubmitId && (
            <div style={{ fontSize: 12, color: 'var(--accent)', display: 'flex', justifyContent: 'space-between' }}>
              <span>Resubmitting a new version for a rejected/expired document.</span>
              <button type="button" className="btn-link" onClick={() => setResubmitId(null)}>Cancel</button>
            </div>
          )}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 8 }}>
            <select
              className="input"
              value={reqId}
              onChange={(e) => {
                setReqId(e.target.value);
                const rq = requirements.find((r) => r.id === e.target.value);
                if (rq) {
                  setCategory(rq.category);
                  if (!title) setTitle(rq.name);
                }
              }}
            >
              <option value="">Other / Supporting Doc</option>
              {requirements.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} {r.is_required ? '(Required)' : ''}
                </option>
              ))}
            </select>
            <select className="input" value={category} onChange={(e) => setCategory(e.target.value)} disabled={Boolean(reqId)}>
              {['ADMISSION', 'EMPLOYMENT', 'IDENTITY', 'MEDICAL', 'LEAVE', 'CONDONATION', 'OTHER'].map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
            <input className="input" placeholder="Document title" value={title} onChange={(e) => setTitle(e.target.value)} required />
            <input className="input" type="date" title="Expiry date (optional)" value={expiresAt} onChange={(e) => setExpiresAt(e.target.value)} />
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <input
              type="file"
              accept=".pdf,.jpg,.jpeg,.png,.webp"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              required
              style={{ fontSize: 12 }}
            />
            {needsConsent && (
              <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 6, color: 'var(--text-primary)' }}>
                <input type="checkbox" checked={consentGiven} onChange={(e) => setConsentGiven(e.target.checked)} />
                <ShieldCheck size={14} /> I consent to private storage of this sensitive document for verification only.
              </label>
            )}
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !file}>
              <Upload size={14} /> {busy ? 'Uploading…' : 'Upload Securely'}
            </button>
          </div>
        </form>

        {msg && <div style={{ fontSize: 12, color: '#047857' }}>{msg}</div>}
        {error && <div style={{ fontSize: 12, color: '#b91c1c' }}>{error}</div>}

        {documents.length === 0 ? (
          <div className="muted" style={{ fontSize: 13 }}>No documents uploaded yet.</div>
        ) : (
          <div style={{ display: 'grid', gap: 8 }}>
            {documents.map((d) => (
              <div
                key={d.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 10,
                  flexWrap: 'wrap',
                  padding: '8px 12px',
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 8,
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: 13, display: 'flex', alignItems: 'center', gap: 6 }}>
                    {d.is_sensitive ? <Lock size={12} /> : null}
                    {d.title} <span className="muted" style={{ fontSize: 11 }}>v{d.version}</span>
                  </div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    {d.category} · {d.file_name} {d.expires_at ? `· Expires ${d.expires_at}` : ''}
                    {d.review_comment ? ` · Note: ${d.review_comment}` : ''}
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ ...STATUS_STYLE[d.status], padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 600 }}>
                    {d.status}
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => downloadPrivateDocument(d.id, d.file_name).catch((err) => setError(errorMessage(err)))}
                    title="Authenticated download"
                  >
                    <Download size={13} />
                  </button>
                  {(d.status === 'REJECTED' || d.status === 'EXPIRED') && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => {
                        setResubmitId(d.id);
                        setTitle(d.title);
                        setCategory(d.category);
                        setReqId(d.requirement_id || '');
                      }}
                    >
                      Resubmit
                    </button>
                  )}
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleDelete(d)} title="Delete & purge file">
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
