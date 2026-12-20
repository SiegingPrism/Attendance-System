import React, { useCallback, useEffect, useState } from 'react';
import { Award } from 'lucide-react';
import { api, errorMessage } from '../../api/client';

interface SubjectMark {
  id: string;
  subject_code: string;
  subject_name: string;
  total_marks: number;
  max_marks: number;
  percentage: number;
  grade: string;
  grade_point: number;
  is_pass: number;
}

interface ExamSummary {
  exam_id: string;
  exam_name: string;
  sgpa: number;
  percentage: number;
  subjects: SubjectMark[];
}

interface ReportCard {
  cgpa: number;
  overall_percentage: number;
  exams: ExamSummary[];
}

export const StudentResultsCard: React.FC<{ studentId: string }> = ({ studentId }) => {
  const [data, setData] = useState<ReportCard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api<ReportCard>('GET', `/api/results/student/${studentId}`);
      setData(res);
    } catch {
      // quietly omit when no results published yet
    }
  }, [studentId]);

  useEffect(() => { load(); }, [load]);

  if (!data || data.exams.length === 0) return null;

  const requestReval = async (markId: string) => {
    setError(null); setMsg(null);
    try {
      await api('POST', '/api/results/revaluations', {
        mark_id: markId,
        request_type: 'REVALUATION',
        reason: 'Requesting answer-script verification and revaluation.',
      });
      setMsg('Revaluation request submitted.');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head">
        <div>
          <div className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Award size={16} /> Published Examination Results
          </div>
          <div className="panel-subtitle">
            CGPA: <strong>{data.cgpa}</strong> · Overall: <strong>{data.overall_percentage}%</strong>
          </div>
        </div>
      </div>
      <div style={{ padding: 14, display: 'grid', gap: 12 }}>
        {msg && <div style={{ fontSize: 12, color: '#047857' }}>{msg}</div>}
        {error && <div style={{ fontSize: 12, color: '#b91c1c' }}>{error}</div>}
        {data.exams.map((ex) => (
          <div key={ex.exam_id} style={{ border: '1px solid var(--border-subtle)', borderRadius: 8, padding: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8, fontSize: 13 }}>
              <strong>{ex.exam_name}</strong>
              <span className="muted">SGPA: <strong>{ex.sgpa}</strong> · {ex.percentage}%</span>
            </div>
            <div className="table-scroll" style={{ maxHeight: 220 }}>
              <table className="data-table">
                <thead><tr><th>Subject</th><th>Marks</th><th>Grade</th><th>Result</th><th>Action</th></tr></thead>
                <tbody>
                  {ex.subjects.map((s) => (
                    <tr key={s.id}>
                      <td>{s.subject_code} — {s.subject_name}</td>
                      <td>{s.total_marks} / {s.max_marks} ({s.percentage}%)</td>
                      <td><strong>{s.grade}</strong></td>
                      <td>{s.is_pass ? 'PASS' : 'FAIL'}</td>
                      <td>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => requestReval(s.id)}>
                          Revaluation
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
