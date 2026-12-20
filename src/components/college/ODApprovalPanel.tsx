import React, { useCallback, useEffect, useState } from 'react';
import { ShieldCheck, Plus, CheckCircle2, XCircle, AlertCircle } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

interface ODRequest {
  id: string;
  student_name: string;
  roll_number: string;
  semester: number;
  division: string;
  title: string;
  category: 'EVENT' | 'HACKATHON' | 'INTERNSHIP' | 'SPORTS' | 'CONFERENCE' | 'OTHER';
  start_date: string;
  end_date: string;
  reason: string;
  status: 'SUBMITTED' | 'FACULTY_APPROVED' | 'HOD_APPROVED' | 'APPROVED' | 'REJECTED';
  last_comment?: string;
  created_at: string;
}

interface ODApprovalPanelProps {
  mode: 'STUDENT' | 'FACULTY' | 'ADMIN';
}

const STATUS_LABEL: Record<ODRequest['status'], string> = {
  SUBMITTED: '1/3 Awaiting Faculty',
  FACULTY_APPROVED: '2/3 Awaiting HOD',
  HOD_APPROVED: '3/3 Awaiting Dean/Admin',
  APPROVED: 'Approved ✓',
  REJECTED: 'Rejected',
};

export const ODApprovalPanel: React.FC<ODApprovalPanelProps> = ({ mode }) => {
  const [items, setItems] = useState<ODRequest[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [showForm, setShowForm] = useState(false);

  const [title, setTitle] = useState('');
  const [category, setCategory] = useState<ODRequest['category']>('HACKATHON');
  const [startDate, setStartDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [endDate, setEndDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [reason, setReason] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api<{ requests: ODRequest[] }>('GET', '/api/college/od-requests');
      setItems(res.requests);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyId('create');
    setError('');
    try {
      await api('POST', '/api/college/od-requests', {
        title: title.trim(),
        category,
        start_date: startDate,
        end_date: endDate,
        reason: reason.trim(),
      });
      setTitle('');
      setReason('');
      setShowForm(false);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleAdvance = async (id: string, action: 'APPROVE' | 'REJECT') => {
    setBusyId(id);
    setError('');
    try {
      await api('POST', `/api/college/od-requests/${id}/advance`, { action, comment: '' });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const canAct = (item: ODRequest) => {
    if (item.status === 'APPROVED' || item.status === 'REJECTED') return false;
    if (mode === 'FACULTY') return item.status === 'SUBMITTED';
    if (mode === 'ADMIN') return true;
    return false;
  };

  return (
    <div className="section" style={{ marginTop: '1.25rem' }}>
      <div className="section-head" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
        <div>
          <div className="section-title">
            <ShieldCheck size={16} color="var(--blue-600)" /> On-Duty (OD) Approval Chain
          </div>
          <div className="section-subtitle">
            3-step workflow: Faculty → HOD → Dean / Admin approval for events, hackathons, and internships.
          </div>
        </div>
        {mode === 'STUDENT' && (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setShowForm((v) => !v)}>
            <Plus size={13} /> {showForm ? 'Close' : 'Request OD'}
          </button>
        )}
      </div>

      {error && (
        <div className="alert alert-danger" style={{ marginBottom: '0.75rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <AlertCircle size={15} /> {error}
        </div>
      )}

      {mode === 'STUDENT' && showForm && (
        <form onSubmit={(e) => void handleSubmit(e)} style={{ display: 'grid', gap: '0.6rem', padding: '1rem', borderRadius: 'var(--r-md)', background: 'var(--gray-50)', border: '1px solid var(--gray-200)', marginBottom: '1rem' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '0.5rem' }}>
            <select className="form-select form-select-sm" value={category} onChange={(e) => setCategory(e.target.value as ODRequest['category'])}>
              <option value="HACKATHON">Hackathon</option>
              <option value="INTERNSHIP">Internship</option>
              <option value="CONFERENCE">Conference</option>
              <option value="SPORTS">Sports</option>
              <option value="EVENT">College Event</option>
              <option value="OTHER">Other</option>
            </select>
            <input required type="date" className="form-input form-input-sm" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            <input required type="date" className="form-input form-input-sm" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
          </div>
          <input required className="form-input form-input-sm" placeholder="Event / activity title" value={title} onChange={(e) => setTitle(e.target.value)} />
          <textarea required className="form-input form-input-sm" rows={2} placeholder="Brief justification and organizer details…" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busyId === 'create'}>
              {busyId === 'create' ? 'Submitting…' : 'Submit OD Request'}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div style={{ fontSize: '0.85rem', color: 'var(--gray-500)' }}>Loading OD requests…</div>
      ) : items.length === 0 ? (
        <div style={{ fontSize: '0.85rem', color: 'var(--gray-500)' }}>No On-Duty requests yet.</div>
      ) : (
        <div style={{ display: 'grid', gap: '0.55rem' }}>
          {items.map((item) => (
            <div key={item.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem', padding: '0.8rem 1rem', borderRadius: 'var(--r-md)', border: '1px solid var(--gray-200)', background: '#fff', flexWrap: 'wrap' }}>
              <div>
                <div style={{ fontSize: '0.88rem', fontWeight: 700, color: 'var(--gray-900)' }}>
                  {item.title}{' '}
                  <span style={{ fontSize: '0.68rem', fontWeight: 700, padding: '0.12rem 0.45rem', borderRadius: 'var(--r-full)', background: item.status === 'APPROVED' ? 'var(--green-50)' : item.status === 'REJECTED' ? 'var(--red-50)' : 'var(--blue-50)', color: item.status === 'APPROVED' ? 'var(--green-700)' : item.status === 'REJECTED' ? 'var(--red-700)' : 'var(--blue-700)', marginLeft: 4 }}>
                    {STATUS_LABEL[item.status]}
                  </span>
                </div>
                <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)', marginTop: 2 }}>
                  {mode !== 'STUDENT' ? `${item.student_name} (${item.roll_number}, Sem ${item.semester} ${item.division}) · ` : ''}
                  {item.category} · {item.start_date} → {item.end_date}
                </div>
              </div>
              {canAct(item) && (
                <div style={{ display: 'flex', gap: '0.4rem' }}>
                  <button type="button" className="btn btn-primary btn-xs" disabled={busyId === item.id} onClick={() => void handleAdvance(item.id, 'APPROVE')}>
                    <CheckCircle2 size={12} /> Approve Step
                  </button>
                  <button type="button" className="btn btn-danger btn-xs" disabled={busyId === item.id} onClick={() => void handleAdvance(item.id, 'REJECT')}>
                    <XCircle size={12} /> Reject
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
