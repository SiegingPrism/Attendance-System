import React, { useState } from 'react';
import { useAttendance } from '../../context/AttendanceContext';
import { X, ArrowUpCircle, CheckCircle2, AlertCircle } from 'lucide-react';
import { errorMessage } from '../../api/client';

interface PromoteStudentsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: (msg: string) => void;
}

export const PromoteStudentsModal: React.FC<PromoteStudentsModalProps> = ({ isOpen, onClose, onSuccess }) => {
  const { students, departments, classes, subjects, promoteStudents } = useAttendance();
  const [fromSemester, setFromSemester] = useState<string>('3');
  const [fromDepartment, setFromDepartment] = useState<string>('ALL');
  const [targetSemester, setTargetSemester] = useState<number>(4);
  const [targetDivision, setTargetDivision] = useState<string>('');
  const [replaceEnrollments, setReplaceEnrollments] = useState<boolean>(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ promoted: number; enrolled: number } | null>(null);

  if (!isOpen) return null;

  const matchingStudents = students.filter((s) => {
    if (s.semester.toString() !== fromSemester) return false;
    if (fromDepartment !== 'ALL' && s.department_id !== fromDepartment) return false;
    return true;
  });

  // Preview target cohort -> classes mapping before applying
  const previewCohorts = Array.from(
    matchingStudents.reduce((acc, stu) => {
      const div = (targetDivision.trim() || stu.division).toUpperCase();
      const entry = acc.get(div) ?? { division: div, count: 0 };
      entry.count += 1;
      acc.set(div, entry);
      return acc;
    }, new Map<string, { division: string; count: number }>()).values(),
  ).map((g) => {
    const targetClasses = classes.filter(
      (c) => c.semester === targetSemester && c.division.toUpperCase() === g.division,
    );
    return {
      ...g,
      targetClasses: targetClasses.map((c) => {
        const sub = subjects.find((s) => s.id === c.subject_id);
        return sub ? `${sub.code} (${sub.name})` : c.id;
      }),
    };
  });
  const hasMissingCohortClasses = previewCohorts.some((g) => g.targetClasses.length === 0);

  const close = () => {
    if (submitting) return;
    setError(null);
    setResult(null);
    onClose();
  };

  const handlePromote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (matchingStudents.length === 0 || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await promoteStudents({
        studentIds: matchingStudents.map((s) => s.id),
        targetSemester,
        targetDivision: targetDivision.trim() || undefined,
        replaceEnrollments,
      });
      setResult(res);
      onSuccess?.(`Promoted ${res.promoted} student(s) to Semester ${targetSemester} (${res.enrolled} class enrollments added).`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={close}>
      <div className="modal-box" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ArrowUpCircle size={18} color="var(--blue-600)" />
            <h2 style={{ margin: 0, fontSize: '1.0625rem', fontWeight: 700 }}>Bulk Student Semester Promotion</h2>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={close} disabled={submitting} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handlePromote}>
          <div className="modal-body">
            {result ? (
              <div className="alert alert-success">
                <CheckCircle2 size={16} style={{ flexShrink: 0 }} />
                <span>
                  Promoted <strong>{result.promoted}</strong> student(s) to Semester {targetSemester} and created{' '}
                  <strong>{result.enrolled}</strong> class enrollment(s).
                </span>
              </div>
            ) : (
              <>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
                  <div className="form-group">
                    <label className="form-label">From Semester</label>
                    <select
                      className="form-select"
                      value={fromSemester}
                      onChange={(e) => {
                        const sem = e.target.value;
                        setFromSemester(sem);
                        setTargetSemester(Math.min(8, Number(sem) + 1));
                      }}
                    >
                      {[1, 2, 3, 4, 5, 6, 7].map((s) => (
                        <option key={s} value={s}>Semester {s}</option>
                      ))}
                    </select>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Department</label>
                    <select className="form-select" value={fromDepartment} onChange={(e) => setFromDepartment(e.target.value)}>
                      <option value="ALL">All Departments</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>{d.name} ({d.code})</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
                  <div className="form-group">
                    <label className="form-label">Promote To Semester</label>
                    <select
                      className="form-select"
                      value={targetSemester}
                      onChange={(e) => setTargetSemester(Number(e.target.value))}
                    >
                      {[2, 3, 4, 5, 6, 7, 8].map((s) => (
                        <option key={s} value={s}>Semester {s}</option>
                      ))}
                    </select>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Target Division (optional)</label>
                    <input
                      type="text"
                      className="form-input"
                      placeholder="Keep existing"
                      value={targetDivision}
                      onChange={(e) => setTargetDivision(e.target.value)}
                      maxLength={10}
                    />
                  </div>
                </div>

                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.8125rem', marginBottom: '0.75rem', cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={replaceEnrollments}
                    onChange={(e) => setReplaceEnrollments(e.target.checked)}
                  />
                  Replace old semester class enrollments with Semester {targetSemester} classes
                </label>

                <div className="alert alert-info" style={{ fontSize: '0.8125rem', flexDirection: 'column', alignItems: 'flex-start', gap: 6 }}>
                  <span><strong>{matchingStudents.length}</strong> student(s) in Semester {fromSemester} will be promoted to Semester {targetSemester}.</span>
                  {previewCohorts.length > 0 && (
                    <div style={{ width: '100%', fontSize: '0.75rem', display: 'flex', flexDirection: 'column', gap: 4 }}>
                      {previewCohorts.map((g) => (
                        <div key={g.division} style={{ color: g.targetClasses.length === 0 ? 'var(--red-600)' : 'inherit' }}>
                          <strong>Div {g.division} ({g.count} student{g.count === 1 ? '' : 's'}):</strong>{' '}
                          {g.targetClasses.length > 0
                            ? `${g.targetClasses.length} class(es) — ${g.targetClasses.join(', ')}`
                            : `No classes exist for Sem ${targetSemester} Div ${g.division} (create classes first).`}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {error && (
                  <div className="alert alert-danger" style={{ marginTop: '0.75rem', fontSize: '0.8125rem' }}>
                    <AlertCircle size={15} style={{ flexShrink: 0 }} />
                    <span>{error}</span>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="modal-foot">
            <button type="button" className="btn btn-secondary" onClick={close} disabled={submitting}>
              {result ? 'Done' : 'Cancel'}
            </button>
            {!result && (
              <button type="submit" className="btn btn-primary" disabled={matchingStudents.length === 0 || hasMissingCohortClasses || submitting}>
                {submitting ? 'Promoting…' : `Promote ${matchingStudents.length} Student(s)`}
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
};
