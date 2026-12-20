import React, { useCallback, useEffect, useState } from 'react';
import { BookOpen, Upload, Download, AlertTriangle, CheckCircle2, Trash2, Printer } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import { exportToCSV } from '../../utils/exportUtils';

interface SyllabusTopic {
  id: string;
  subject_id: string;
  subject_name: string;
  subject_code: string;
  department_name: string | null;
  unit_number: number;
  chapter: string;
  topic: string;
  planned_hours: number;
  version: number;
  status: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED';
  actual_hours: number;
  revision_count: number;
}

interface SubjectAnalytic {
  subject_id: string;
  subject_code: string;
  subject_name: string;
  department_name: string;
  total_topics: number;
  completed_topics: number;
  in_progress_topics: number;
  pending_topics: number;
  planned_hours: number;
  actual_hours: number;
  completion_pct: number;
  behind_schedule: boolean;
  estimated_completion_date: string | null;
}

interface DeptAnalytic {
  department_name: string;
  total_topics: number;
  completed_topics: number;
  planned_hours: number;
  actual_hours: number;
  completion_pct: number;
}

interface ParsedRow {
  subject_code: string;
  unit_number: number;
  chapter: string;
  topic: string;
  planned_hours: number;
}

export const SyllabusTab: React.FC = () => {
  const { subjects, academicTerms, departments, permissions } = useAttendance();
  const canManage = permissions.length === 0 || permissions.includes('classes.manage');

  const [topics, setTopics] = useState<SyllabusTopic[]>([]);
  const [analytics, setAnalytics] = useState<{ term_elapsed_pct: number; subjects: SubjectAnalytic[]; departments: DeptAnalytic[] } | null>(null);
  const [filterSubject, setFilterSubject] = useState('ALL');
  const [filterDept, setFilterDept] = useState('ALL');
  const [filterTerm, setFilterTerm] = useState('');
  const [previewRows, setPreviewRows] = useState<ParsedRow[]>([]);
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (filterSubject !== 'ALL') qs.set('subject_id', filterSubject);
      if (filterDept !== 'ALL') qs.set('department_id', filterDept);
      if (filterTerm) qs.set('term_id', filterTerm);
      const aqs = new URLSearchParams();
      if (filterDept !== 'ALL') aqs.set('department_id', filterDept);
      if (filterTerm) aqs.set('term_id', filterTerm);
      const [tRes, aRes] = await Promise.all([
        api<{ topics: SyllabusTopic[] }>('GET', `/api/syllabus/topics?${qs.toString()}`),
        api<{ term_elapsed_pct: number; subjects: SubjectAnalytic[]; departments: DeptAnalytic[] }>('GET', `/api/syllabus/analytics?${aqs.toString()}`),
      ]);
      setTopics(tRes.topics);
      setAnalytics(aRes);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [filterSubject, filterDept, filterTerm]);

  useEffect(() => {
    void load();
  }, [load]);

  const downloadTemplate = async () => {
    const xlsx = await import('xlsx');
    const wb = xlsx.utils.book_new();
    const sheet = xlsx.utils.aoa_to_sheet([
      ['subject_code', 'unit_number', 'chapter', 'topic', 'planned_hours'],
      [subjects[0]?.code || 'CS301', 1, 'Introduction', 'Overview & Syllabus', 2],
      [subjects[0]?.code || 'CS301', 1, 'Introduction', 'Core Concepts', 3],
    ]);
    xlsx.utils.book_append_sheet(wb, sheet, 'Syllabus');
    const ref = xlsx.utils.aoa_to_sheet([['subject_code', 'subject_name'], ...subjects.map((s) => [s.code, s.name])]);
    xlsx.utils.book_append_sheet(wb, ref, 'Subjects Reference');
    xlsx.writeFile(wb, 'attendpulse-syllabus-topics-template.xlsx');
  };

  const handleFile = async (file: File) => {
    setError(null);
    setMessage(null);
    try {
      const xlsx = await import('xlsx');
      const buf = await file.arrayBuffer();
      const wb = xlsx.read(new Uint8Array(buf), { type: 'array' });
      const raw = xlsx.utils.sheet_to_json<Record<string, unknown>>(wb.Sheets[wb.SheetNames[0]], { defval: '' });
      const rows: ParsedRow[] = raw.map((r) => ({
        subject_code: String(r.subject_code ?? r.SubjectCode ?? r.code ?? '').trim(),
        unit_number: Math.max(1, Number(r.unit_number ?? r.unit ?? 1) || 1),
        chapter: String(r.chapter ?? r.Chapter ?? 'General').trim(),
        topic: String(r.topic ?? r.Topic ?? '').trim(),
        planned_hours: Math.max(0.5, Number(r.planned_hours ?? r.hours ?? 1) || 1),
      })).filter((r) => r.subject_code && r.topic);
      if (rows.length === 0) {
        setError('No valid rows found. Include subject_code, unit_number, chapter, topic, and planned_hours.');
        return;
      }
      setPreviewRows(rows);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const confirmImport = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const res = await api<{ imported: number; skipped_duplicates: number }>('POST', '/api/syllabus/topics/import', {
        rows: previewRows,
        term_id: filterTerm || null,
        replace_existing: replaceExisting,
      });
      setMessage(`Imported ${res.imported} topic(s) (${res.skipped_duplicates} duplicate(s) skipped).`);
      setPreviewRows([]);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (id: string) => {
    setBusy(true);
    try {
      await api('DELETE', `/api/syllabus/topics/${id}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleExportCSV = () => {
    if (!analytics) return;
    exportToCSV(
      'Syllabus_Progress_Report',
      ['Code', 'Subject', 'Department', 'Total Topics', 'Completed', 'Pending', 'Planned Hrs', 'Actual Hrs', 'Completion %', 'Behind Schedule', 'Est. Completion'],
      analytics.subjects.map((s) => [
        s.subject_code, s.subject_name, s.department_name, s.total_topics, s.completed_topics,
        s.pending_topics, s.planned_hours, s.actual_hours, `${s.completion_pct}%`,
        s.behind_schedule ? 'YES' : 'NO', s.estimated_completion_date || '—',
      ]),
    );
  };

  const handleExportPDF = () => {
    window.print();
  };

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)', display: 'flex', alignItems: 'center', gap: 6 }}>
            <BookOpen size={17} color="var(--blue-600)" /> Syllabus Completion &amp; Lecture Progress
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--gray-500)' }}>
            Manage unit/chapter topics, track planned vs actual hours, and monitor behind-schedule subjects
            {analytics ? ` · Term elapsed: ${analytics.term_elapsed_pct}%` : ''}
          </div>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void downloadTemplate()}>
            <Download size={13} /> Template
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleExportCSV}>
            <Download size={13} /> Export CSV
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleExportPDF}>
            <Printer size={13} /> Print / PDF
          </button>
        </div>
      </div>

      {/* Filters & Upload */}
      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '1rem', padding: '0.75rem', background: 'var(--gray-50)', borderRadius: 'var(--r-md)', border: '1px solid var(--gray-200)', alignItems: 'center' }}>
        <select className="form-input form-input-sm" value={filterDept} onChange={(e) => setFilterDept(e.target.value)} style={{ width: 'auto' }}>
          <option value="ALL">All Departments</option>
          {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
        <select className="form-input form-input-sm" value={filterSubject} onChange={(e) => setFilterSubject(e.target.value)} style={{ width: 'auto' }}>
          <option value="ALL">All Subjects</option>
          {subjects.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}
        </select>
        <select className="form-input form-input-sm" value={filterTerm} onChange={(e) => setFilterTerm(e.target.value)} style={{ width: 'auto' }}>
          <option value="">Active Term</option>
          {academicTerms.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        {canManage && (
          <label className="btn btn-primary btn-sm" style={{ marginLeft: 'auto', cursor: 'pointer' }}>
            <Upload size={13} /> Upload Topics (.xlsx / .csv)
            <input type="file" accept=".xlsx,.xls,.csv" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void handleFile(f); e.target.value = ''; }} />
          </label>
        )}
      </div>

      {previewRows.length > 0 && (
        <div className="card" style={{ padding: '0.875rem', marginBottom: '1rem', borderColor: 'var(--blue-200)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem', flexWrap: 'wrap', gap: 6 }}>
            <strong style={{ fontSize: '0.85rem' }}>Preview: {previewRows.length} syllabus topic(s) ready to import</strong>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <label style={{ fontSize: '0.78rem', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <input type="checkbox" checked={replaceExisting} onChange={(e) => setReplaceExisting(e.target.checked)} />
                Replace unlogged topics (new version)
              </label>
              <button type="button" className="btn btn-primary btn-xs" disabled={busy} onClick={() => void confirmImport()}>Confirm Import</button>
              <button type="button" className="btn btn-ghost btn-xs" onClick={() => setPreviewRows([])}>Cancel</button>
            </div>
          </div>
          <div className="table-scroll" style={{ maxHeight: 200 }}>
            <table className="data-table">
              <thead><tr><th>Subject</th><th>Unit</th><th>Chapter</th><th>Topic</th><th>Planned Hrs</th></tr></thead>
              <tbody>
                {previewRows.slice(0, 50).map((r, i) => (
                  <tr key={i}><td>{r.subject_code}</td><td>U{r.unit_number}</td><td>{r.chapter}</td><td>{r.topic}</td><td>{r.planned_hours}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {error && <div className="alert alert-danger" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{error}</div>}
      {message && <div className="alert alert-success" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>{message}</div>}

      {/* Department-wise comparison */}
      {analytics && analytics.departments.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
          {analytics.departments.map((d) => (
            <div key={d.department_name} className="card" style={{ padding: '0.75rem 0.875rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontWeight: 700, fontSize: '0.8125rem' }}>{d.department_name}</span>
                <strong style={{ color: 'var(--blue-600)' }}>{d.completion_pct}%</strong>
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)', marginTop: 2 }}>
                {d.completed_topics}/{d.total_topics} topics · {d.actual_hours}/{d.planned_hours} hrs
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Subject-wise completion analytics */}
      {analytics && analytics.subjects.length > 0 && (
        <div className="table-scroll" style={{ maxHeight: 300, marginBottom: '1.25rem' }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Subject</th>
                <th>Department</th>
                <th>Topics</th>
                <th>Hours (Act / Plan)</th>
                <th>Progress</th>
                <th>Status</th>
                <th>Est. Completion</th>
              </tr>
            </thead>
            <tbody>
              {analytics.subjects.map((s) => (
                <tr key={s.subject_id}>
                  <td><strong>{s.subject_code}</strong> · {s.subject_name}</td>
                  <td>{s.department_name}</td>
                  <td>{s.completed_topics}/{s.total_topics} ({s.pending_topics} pending)</td>
                  <td>{s.actual_hours} / {s.planned_hours}h</td>
                  <td><strong>{s.completion_pct}%</strong></td>
                  <td>
                    {s.total_topics === 0 ? (
                      <span className="badge" style={{ background: 'var(--gray-100)', color: 'var(--gray-600)' }}>No Syllabus</span>
                    ) : s.behind_schedule ? (
                      <span className="badge badge-danger" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <AlertTriangle size={11} /> Behind
                      </span>
                    ) : (
                      <span className="badge badge-success" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <CheckCircle2 size={11} /> On Track
                      </span>
                    )}
                  </td>
                  <td style={{ fontSize: '0.78rem', color: 'var(--gray-500)' }}>{s.estimated_completion_date || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Topics list */}
      <div className="table-scroll" style={{ maxHeight: 420 }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Subject</th>
              <th>Unit / Chapter</th>
              <th>Topic</th>
              <th>Hours</th>
              <th>Status</th>
              <th>Ver.</th>
              {canManage && <th style={{ textAlign: 'right' }}>Actions</th>}
            </tr>
          </thead>
          <tbody>
            {topics.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 7 : 6} style={{ textAlign: 'center', color: 'var(--gray-400)', padding: '1.5rem' }}>
                  No structured syllabus topics uploaded yet. Download the Excel template above to get started.
                </td>
              </tr>
            ) : (
              topics.map((t) => (
                <tr key={t.id}>
                  <td><strong>{t.subject_code}</strong></td>
                  <td>Unit {t.unit_number} · {t.chapter}</td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{t.topic}</div>
                    {t.revision_count > 0 && <div style={{ fontSize: '0.7rem', color: 'var(--blue-600)' }}>{t.revision_count} revision(s)</div>}
                  </td>
                  <td>{t.actual_hours}/{t.planned_hours}h</td>
                  <td>
                    <span className={`badge ${t.status === 'COMPLETED' ? 'badge-success' : t.status === 'IN_PROGRESS' ? 'badge-warning' : ''}`}>
                      {t.status.replace('_', ' ')}
                    </span>
                  </td>
                  <td>v{t.version}</td>
                  {canManage && (
                    <td style={{ textAlign: 'right' }}>
                      <button type="button" className="btn btn-ghost btn-sm" style={{ color: 'var(--red-600)' }} onClick={() => void handleDelete(t.id)} disabled={busy}>
                        <Trash2 size={13} />
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
