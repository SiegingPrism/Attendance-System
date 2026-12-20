import React, { useCallback, useEffect, useState } from 'react';
import { ShieldCheck, Lock, Plus, Download, Printer, CheckCircle2, XCircle } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import { exportToCSV } from '../../utils/exportUtils';

interface ExamItem {
  id: string;
  name: string;
  exam_type: 'MIDTERM' | 'PRACTICAL' | 'INTERNAL' | 'FINAL' | 'SUPPLEMENTARY';
  term_id: string | null;
  term_name: string | null;
  exam_date: string | null;
  cutoff_date: string | null;
  min_overall_threshold: number;
  status: 'DRAFT' | 'FROZEN' | 'PUBLISHED';
  frozen_at: string | null;
}

interface EligibilityRow {
  student_id: string;
  name: string;
  roll_number: string;
  enrollment_number: string;
  semester: number;
  division: string;
  department_name: string;
  conducted: number;
  attended_credit: number;
  raw_ratio: number | null;
  display_pct: number | null;
  classes_needed: number;
  decision: 'ELIGIBLE' | 'SHORTAGE' | 'PENDING_REVIEW' | 'CONDONED' | 'DETAINED' | 'NO_RECORDS';
  reason: string | null;
  frozen: boolean;
}

interface CondonationReq {
  id: string;
  student_name: string;
  roll_number: string;
  exam_name: string | null;
  reason: string;
  document_name: string | null;
  status: 'PENDING' | 'RECOMMENDED' | 'APPROVED' | 'REJECTED';
  faculty_recommendation: string | null;
  admin_comment: string | null;
}

export const ExamEligibilityTab: React.FC = () => {
  const { academicTerms, minAttendanceThreshold, permissions } = useAttendance();
  const canManage = permissions.length === 0 || permissions.includes('settings.manage');

  const [exams, setExams] = useState<ExamItem[]>([]);
  const [selectedExamId, setSelectedExamId] = useState('');
  const [rows, setRows] = useState<EligibilityRow[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [condonations, setCondonations] = useState<CondonationReq[]>([]);
  const [filterCat, setFilterCat] = useState('ALL');
  const [name, setName] = useState('');
  const [examType, setExamType] = useState<ExamItem['exam_type']>('FINAL');
  const [termId, setTermId] = useState('');
  const [cutoffDate, setCutoffDate] = useState('');
  const [thresholdPct, setThresholdPct] = useState(Math.round(minAttendanceThreshold * 100));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadBase = useCallback(async () => {
    try {
      const [eRes, cRes] = await Promise.all([
        api<{ exams: ExamItem[] }>('GET', '/api/exams'),
        api<{ requests: CondonationReq[] }>('GET', '/api/condonations'),
      ]);
      setExams(eRes.exams);
      setCondonations(cRes.requests);
      if (eRes.exams.length > 0 && !selectedExamId) {
        setSelectedExamId(eRes.exams[0].id);
      }
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [selectedExamId]);

  const loadEligibility = useCallback(async (eid: string) => {
    if (!eid) return;
    try {
      const res = await api<{ counts: Record<string, number>; students: EligibilityRow[] }>('GET', `/api/exams/${encodeURIComponent(eid)}/eligibility`);
      setCounts(res.counts);
      setRows(res.students);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void loadBase();
  }, [loadBase]);

  useEffect(() => {
    if (selectedExamId) void loadEligibility(selectedExamId);
  }, [selectedExamId, loadEligibility]);

  const selectedExam = exams.find((e) => e.id === selectedExamId) ?? null;

  const handleCreateExam = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const created = await api<ExamItem>('POST', '/api/exams', {
        name: name.trim(),
        exam_type: examType,
        term_id: termId || null,
        cutoff_date: cutoffDate || null,
        min_overall_threshold: Math.max(0, Math.min(100, thresholdPct)) / 100,
      });
      setName('');
      setSelectedExamId(created.id);
      setMsg('Examination created.');
      await loadBase();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDecision = async (studentId: string, decision: 'CONDONED' | 'DETAINED' | 'ELIGIBLE' | 'PENDING_REVIEW') => {
    if (!selectedExam) return;
    const reason = window.prompt(`Reason for marking student as ${decision}:`)?.trim();
    if (!reason) return;
    setBusy(true);
    setError(null);
    try {
      await api('POST', `/api/exams/${selectedExam.id}/decisions`, { student_id: studentId, decision, reason });
      await loadEligibility(selectedExam.id);
      setMsg(`Recorded ${decision} decision.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleFreeze = async () => {
    if (!selectedExam) return;
    if (!window.confirm(`Freeze eligibility snapshot for "${selectedExam.name}"? This locks decisions for historical reference.`)) return;
    setBusy(true);
    try {
      await api('POST', `/api/exams/${selectedExam.id}/freeze`);
      await loadBase();
      await loadEligibility(selectedExam.id);
      setMsg('Eligibility snapshot frozen.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCondonationReview = async (id: string, action: 'APPROVE' | 'REJECT') => {
    const comment = window.prompt(`Optional comment for ${action.toLowerCase()}:`) ?? '';
    setBusy(true);
    try {
      await api('PUT', `/api/condonations/${id}/review`, { action, comment });
      await loadBase();
      if (selectedExamId) await loadEligibility(selectedExamId);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const visibleRows = filterCat === 'ALL' ? rows : rows.filter((r) => r.decision === filterCat);

  const exportCSV = () => {
    if (!selectedExam) return;
    exportToCSV(
      `${selectedExam.name}_Eligibility_List`,
      ['Roll', 'Enrollment', 'Name', 'Dept', 'Cohort', 'Conducted', 'Attended Credit', 'Attendance %', 'Classes Needed', 'Decision', 'Reason'],
      visibleRows.map((r) => [
        r.roll_number, r.enrollment_number, r.name, r.department_name,
        `${r.semester}-${r.division}`, r.conducted, r.attended_credit,
        r.display_pct === null ? '—' : `${r.display_pct}%`, r.classes_needed, r.decision, r.reason || '',
      ]),
    );
  };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)', display: 'flex', alignItems: 'center', gap: 6 }}>
            <ShieldCheck size={17} color="var(--blue-600)" /> Exam Eligibility, Detention &amp; Condonation
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--gray-500)' }}>
            Unrounded thresholds · Human-reviewed detention · Original attendance preserved on condonation
          </div>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          {selectedExam && selectedExam.status !== 'FROZEN' && canManage && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleFreeze()} disabled={busy}>
              <Lock size={13} /> Freeze Snapshot
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" onClick={exportCSV} disabled={!selectedExam}>
            <Download size={13} /> Export CSV
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => window.print()}>
            <Printer size={13} /> Print / PDF
          </button>
        </div>
      </div>

      {canManage && (
        <form onSubmit={(e) => void handleCreateExam(e)} className="card" style={{ padding: '0.875rem', marginBottom: '1rem', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.5rem' }}>
          <input className="form-input form-input-sm" placeholder="Exam name (e.g. Sem 4 Final)" value={name} onChange={(e) => setName(e.target.value)} required />
          <select className="form-input form-input-sm" value={examType} onChange={(e) => setExamType(e.target.value as ExamItem['exam_type'])}>
            <option value="MIDTERM">Midterm</option>
            <option value="PRACTICAL">Practical</option>
            <option value="INTERNAL">Internal</option>
            <option value="FINAL">Final</option>
            <option value="SUPPLEMENTARY">Supplementary</option>
          </select>
          <select className="form-input form-input-sm" value={termId} onChange={(e) => setTermId(e.target.value)}>
            <option value="">Active Term</option>
            {academicTerms.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
          <input type="date" className="form-input form-input-sm" value={cutoffDate} onChange={(e) => setCutoffDate(e.target.value)} title="Cutoff date" />
          <input type="number" min={0} max={100} className="form-input form-input-sm" value={thresholdPct} onChange={(e) => setThresholdPct(Number(e.target.value))} title="Min %" />
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
            <Plus size={13} /> Create Exam
          </button>
        </form>
      )}

      {error && <div className="alert alert-danger" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{error}</div>}
      {msg && <div className="alert alert-success" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{msg}</div>}

      {exams.length > 0 && (
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.875rem' }}>
          <select className="form-input form-input-sm" value={selectedExamId} onChange={(e) => setSelectedExamId(e.target.value)} style={{ width: 'auto', minWidth: 220 }}>
            {exams.map((ex) => (
              <option key={ex.id} value={ex.id}>{ex.name} ({ex.exam_type}) — {ex.status}</option>
            ))}
          </select>
          {(['ALL', 'ELIGIBLE', 'SHORTAGE', 'PENDING_REVIEW', 'CONDONED', 'DETAINED', 'NO_RECORDS'] as const).map((cat) => (
            <button
              key={cat}
              type="button"
              className={`btn btn-xs ${filterCat === cat ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilterCat(cat)}
            >
              {cat.replace('_', ' ')} ({cat === 'ALL' ? rows.length : counts[cat] || 0})
            </button>
          ))}
        </div>
      )}

      {selectedExam && (
        <div className="table-scroll" style={{ maxHeight: 400, marginBottom: '1.25rem' }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Roll</th>
                <th>Student</th>
                <th>Cohort</th>
                <th>Marks</th>
                <th>Attendance</th>
                <th>Recovery</th>
                <th>Decision</th>
                {canManage && selectedExam.status !== 'FROZEN' && <th style={{ textAlign: 'right' }}>Review</th>}
              </tr>
            </thead>
            <tbody>
              {visibleRows.map((r) => (
                <tr key={r.student_id}>
                  <td><strong>{r.roll_number}</strong></td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{r.name}</div>
                    <div style={{ fontSize: '0.7rem', color: 'var(--gray-500)' }}>{r.enrollment_number}</div>
                  </td>
                  <td>{r.semester}-{r.division}</td>
                  <td>{r.attended_credit}/{r.conducted}</td>
                  <td><strong>{r.display_pct === null ? '—' : `${r.display_pct}%`}</strong></td>
                  <td>{r.classes_needed > 0 ? `+${r.classes_needed} classes` : '—'}</td>
                  <td>
                    <span className={`badge ${r.decision === 'ELIGIBLE' || r.decision === 'CONDONED' ? 'badge-success' : r.decision === 'DETAINED' ? 'badge-danger' : r.decision === 'SHORTAGE' ? 'badge-warning' : ''}`}>
                      {r.decision.replace('_', ' ')}
                    </span>
                    {r.reason && <div style={{ fontSize: '0.68rem', color: 'var(--gray-500)' }}>{r.reason}</div>}
                  </td>
                  {canManage && selectedExam.status !== 'FROZEN' && (
                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                      <button type="button" className="btn btn-xs btn-secondary" onClick={() => void handleDecision(r.student_id, 'CONDONED')} style={{ marginRight: 4 }}>Condone</button>
                      <button type="button" className="btn btn-xs btn-danger" onClick={() => void handleDecision(r.student_id, 'DETAINED')}>Detain</button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Condonation requests */}
      <div className="card" style={{ padding: '0.875rem' }}>
        <strong style={{ fontSize: '0.875rem', display: 'block', marginBottom: '0.5rem' }}>Condonation Applications ({condonations.length})</strong>
        <div className="table-scroll" style={{ maxHeight: 260 }}>
          <table className="data-table">
            <thead>
              <tr><th>Student</th><th>Exam</th><th>Reason / Doc</th><th>Status</th>{canManage && <th style={{ textAlign: 'right' }}>Action</th>}</tr>
            </thead>
            <tbody>
              {condonations.length === 0 ? (
                <tr><td colSpan={canManage ? 5 : 4} style={{ textAlign: 'center', color: 'var(--gray-400)', padding: '1rem' }}>No condonation requests.</td></tr>
              ) : (
                condonations.map((c) => (
                  <tr key={c.id}>
                    <td><strong>{c.student_name}</strong> ({c.roll_number})</td>
                    <td>{c.exam_name || 'General'}</td>
                    <td>{c.reason}{c.document_name ? ` · [${c.document_name}]` : ''}</td>
                    <td><span className={`badge ${c.status === 'APPROVED' ? 'badge-success' : c.status === 'REJECTED' ? 'badge-danger' : 'badge-warning'}`}>{c.status}</span></td>
                    {canManage && (
                      <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                        {c.status !== 'APPROVED' && (
                          <button type="button" className="btn btn-xs btn-primary" onClick={() => void handleCondonationReview(c.id, 'APPROVE')} style={{ marginRight: 4 }}>
                            <CheckCircle2 size={11} /> Approve
                          </button>
                        )}
                        {c.status !== 'REJECTED' && (
                          <button type="button" className="btn btn-xs btn-danger" onClick={() => void handleCondonationReview(c.id, 'REJECT')}>
                            <XCircle size={11} /> Reject
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
