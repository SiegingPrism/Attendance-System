import React, { useCallback, useEffect, useState } from 'react';
import { Award, CheckCircle2, Plus, Send } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';

interface ExamRow { id: string; name: string; exam_type: string; }
interface AssessmentRow { id: string; exam_id: string; subject_code: string; subject_name: string; internal_max: number; external_max: number; practical_max: number; credits: number; }
interface MarkRow { id: string; student_name: string; enrollment_number: string; subject_code: string; total_marks: number; max_marks: number; percentage: number; grade: string; grade_point: number; is_pass: number; }
interface ExamAnalytics { status: string; marks: MarkRow[]; analytics: { total_entries: number; average_percentage: number; pass_rate: number; highest_percentage: number; lowest_percentage: number; grade_distribution: Record<string, number>; }; }
interface RevalRow { id: string; student_name: string; subject_code: string; request_type: string; reason: string; status: string; current_total: number; max_marks: number; }

export const ResultsTab: React.FC = () => {
  const { subjects, students } = useAttendance();
  const [exams, setExams] = useState<ExamRow[]>([]);
  const [selectedExam, setSelectedExam] = useState('');
  const [assessments, setAssessments] = useState<AssessmentRow[]>([]);
  const [analytics, setAnalytics] = useState<ExamAnalytics | null>(null);
  const [revals, setRevals] = useState<RevalRow[]>([]);

  const [subjectId, setSubjectId] = useState('');
  const [intMax, setIntMax] = useState(30);
  const [extMax, setExtMax] = useState(70);
  const [pracMax, setPracMax] = useState(0);
  const [credits, setCredits] = useState(4);

  const [assessId, setAssessId] = useState('');
  const [studentId, setStudentId] = useState('');
  const [intMarks, setIntMarks] = useState(0);
  const [extMarks, setExtMarks] = useState(0);
  const [pracMarks, setPracMarks] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadBase = useCallback(async () => {
    try {
      const [eRes, rRes] = await Promise.all([
        api<{ exams: ExamRow[] }>('GET', '/api/exams'),
        api<{ requests: RevalRow[] }>('GET', '/api/results/revaluations'),
      ]);
      setExams(eRes.exams);
      setRevals(rRes.requests);
      if (!selectedExam && eRes.exams.length) setSelectedExam(eRes.exams[0].id);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [selectedExam]);

  const loadExam = useCallback(async (eid: string) => {
    if (!eid) return;
    try {
      const [aRes, anRes] = await Promise.all([
        api<{ assessments: AssessmentRow[] }>('GET', `/api/results/assessments?exam_id=${eid}`),
        api<ExamAnalytics>('GET', `/api/results/exam/${eid}`),
      ]);
      setAssessments(aRes.assessments);
      setAnalytics(anRes);
      if (aRes.assessments.length && !assessId) setAssessId(aRes.assessments[0].id);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [assessId]);

  useEffect(() => { loadBase(); }, [loadBase]);
  useEffect(() => { if (selectedExam) loadExam(selectedExam); }, [selectedExam, loadExam]);

  const handleAddAssessment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedExam || !subjectId) return;
    setError(null); setMsg(null);
    try {
      await api('POST', '/api/results/assessments', {
        exam_id: selectedExam, subject_id: subjectId, internal_max: intMax, external_max: extMax, practical_max: pracMax, credits,
      });
      setMsg('Assessment added.');
      await loadExam(selectedExam);
    } catch (err) { setError(errorMessage(err)); }
  };

  const handleSaveMark = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assessId || !studentId) return;
    setError(null); setMsg(null);
    try {
      await api('POST', '/api/results/marks', {
        assessment_id: assessId, student_id: studentId, internal_marks: intMarks, external_marks: extMarks, practical_marks: pracMarks,
      });
      setMsg('Mark saved and grade computed.');
      await loadExam(selectedExam);
    } catch (err) { setError(errorMessage(err)); }
  };

  const handleStatus = async (status: 'APPROVED' | 'PUBLISHED') => {
    if (!selectedExam) return;
    setError(null); setMsg(null);
    try {
      await api('PUT', `/api/results/exam/${selectedExam}/status`, { status });
      setMsg(`Exam results marked ${status}.`);
      await loadExam(selectedExam);
    } catch (err) { setError(errorMessage(err)); }
  };

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="panel">
        <div className="panel-head">
          <div>
            <div className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Award size={16} /> Academic Performance & Examination Results
            </div>
            <div className="panel-subtitle">
              Status: <strong>{analytics?.status || 'DRAFT'}</strong> · Configure assessments, enter marks, approve & publish report cards
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <select className="input" value={selectedExam} onChange={(e) => setSelectedExam(e.target.value)} style={{ minWidth: 180 }}>
              {exams.map((ex) => <option key={ex.id} value={ex.id}>{ex.name} ({ex.exam_type})</option>)}
            </select>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleStatus('APPROVED')}>
              <CheckCircle2 size={14} /> Approve
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => handleStatus('PUBLISHED')}>
              <Send size={14} /> Publish
            </button>
          </div>
        </div>
        <div style={{ padding: 14, display: 'grid', gap: 12 }}>
          {msg && <div style={{ fontSize: 12, color: '#047857' }}>{msg}</div>}
          {error && <div style={{ fontSize: 12, color: '#b91c1c' }}>{error}</div>}

          {analytics && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 10 }}>
              <div className="stat-mini"><span className="muted">Entries</span><strong>{analytics.analytics.total_entries}</strong></div>
              <div className="stat-mini"><span className="muted">Average %</span><strong>{analytics.analytics.average_percentage}%</strong></div>
              <div className="stat-mini"><span className="muted">Pass Rate</span><strong>{analytics.analytics.pass_rate}%</strong></div>
              <div className="stat-mini"><span className="muted">Highest</span><strong>{analytics.analytics.highest_percentage}%</strong></div>
            </div>
          )}

          <form onSubmit={handleAddAssessment} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8, alignItems: 'center' }}>
            <select className="input" value={subjectId} onChange={(e) => setSubjectId(e.target.value)} required>
              <option value="">Select Subject</option>
              {subjects.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}
            </select>
            <input className="input" type="number" min={0} placeholder="Internal Max" value={intMax} onChange={(e) => setIntMax(Number(e.target.value))} />
            <input className="input" type="number" min={0} placeholder="External Max" value={extMax} onChange={(e) => setExtMax(Number(e.target.value))} />
            <input className="input" type="number" min={0} placeholder="Practical Max" value={pracMax} onChange={(e) => setPracMax(Number(e.target.value))} />
            <input className="input" type="number" min={1} step={0.5} placeholder="Credits" value={credits} onChange={(e) => setCredits(Number(e.target.value))} />
            <button type="submit" className="btn btn-secondary btn-sm"><Plus size={14} /> Add Assessment</button>
          </form>

          <form onSubmit={handleSaveMark} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8, alignItems: 'center' }}>
            <select className="input" value={assessId} onChange={(e) => setAssessId(e.target.value)} required>
              <option value="">Assessment</option>
              {assessments.map((a) => <option key={a.id} value={a.id}>{a.subject_code} (Max {a.internal_max + a.external_max + a.practical_max})</option>)}
            </select>
            <select className="input" value={studentId} onChange={(e) => setStudentId(e.target.value)} required>
              <option value="">Student</option>
              {students.map((s) => <option key={s.id} value={s.id}>{s.roll_number} — {s.name}</option>)}
            </select>
            <input className="input" type="number" min={0} placeholder="Internal" value={intMarks} onChange={(e) => setIntMarks(Number(e.target.value))} />
            <input className="input" type="number" min={0} placeholder="External" value={extMarks} onChange={(e) => setExtMarks(Number(e.target.value))} />
            <input className="input" type="number" min={0} placeholder="Practical" value={pracMarks} onChange={(e) => setPracMarks(Number(e.target.value))} />
            <button type="submit" className="btn btn-primary btn-sm">Save Mark</button>
          </form>
        </div>
      </div>

      {analytics && analytics.marks.length > 0 && (
        <div className="panel">
          <div className="panel-head"><div className="panel-title">Exam Marksheet ({analytics.marks.length})</div></div>
          <div className="table-scroll" style={{ maxHeight: 320 }}>
            <table className="data-table">
              <thead><tr><th>Student</th><th>Subject</th><th>Marks</th><th>%</th><th>Grade</th><th>GP</th><th>Result</th></tr></thead>
              <tbody>
                {analytics.marks.map((m) => (
                  <tr key={m.id}>
                    <td>{m.student_name}</td>
                    <td>{m.subject_code}</td>
                    <td>{m.total_marks} / {m.max_marks}</td>
                    <td>{m.percentage}%</td>
                    <td><strong>{m.grade}</strong></td>
                    <td>{m.grade_point}</td>
                    <td>{m.is_pass ? 'PASS' : 'FAIL'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {revals.length > 0 && (
        <div className="panel">
          <div className="panel-head"><div className="panel-title">Revaluation & Supplementary Queue ({revals.length})</div></div>
          <div className="table-scroll" style={{ maxHeight: 240 }}>
            <table className="data-table">
              <thead><tr><th>Student</th><th>Subject</th><th>Type</th><th>Current</th><th>Status</th></tr></thead>
              <tbody>
                {revals.map((r) => (
                  <tr key={r.id}>
                    <td>{r.student_name}</td>
                    <td>{r.subject_code}</td>
                    <td>{r.request_type}</td>
                    <td>{r.current_total} / {r.max_marks}</td>
                    <td>{r.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
