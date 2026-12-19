import React, { useCallback, useEffect, useState } from 'react';
import { UserCheck, Trash2, History } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import { getTerminology } from '../../utils/terminology';

type AssignmentRole = 'CLASS_TEACHER' | 'ACADEMIC_COORDINATOR';

interface CohortAssignment {
  id: string;
  institution_id: string;
  department_id: string | null;
  term_id: string | null;
  term_name: string | null;
  semester: number;
  division: string;
  faculty_id: string;
  assignment_role: AssignmentRole;
  effective_from: string | null;
  effective_to: string | null;
  ended_at: string | null;
  replaced_by_id: string | null;
  is_active?: boolean;
  created_at: string;
  faculty_name: string;
  faculty_employee_id: string;
  faculty_email: string;
  department_name: string | null;
}

export const CohortAssignmentsCard: React.FC = () => {
  const { facultyList, departments, academicTerms, currentInstitution, permissions } = useAttendance();
  const terms = getTerminology(currentInstitution?.institution_type);
  const canManage = permissions.length === 0 || permissions.includes('faculty.manage');

  const [assignments, setAssignments] = useState<CohortAssignment[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [semester, setSemester] = useState<number>(currentInstitution?.institution_type === 'SCHOOL' ? 8 : 3);
  const [division, setDivision] = useState<string>('A');
  const [role, setRole] = useState<AssignmentRole>('CLASS_TEACHER');
  const [facultyId, setFacultyId] = useState<string>('');
  const [departmentId, setDepartmentId] = useState<string>('');
  const [termId, setTermId] = useState<string>('');
  const [effectiveFrom, setEffectiveFrom] = useState<string>('');
  const [effectiveTo, setEffectiveTo] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const qs = showHistory ? '?include_history=true' : '';
      const res = await api<{ assignments: CohortAssignment[] }>('GET', `/api/cohort-assignments${qs}`);
      setAssignments(res.assignments);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [showHistory]);

  useEffect(() => {
    void load();
  }, [load]);

  const roleLabel = (r: AssignmentRole) =>
    r === 'CLASS_TEACHER'
      ? currentInstitution?.institution_type === 'SCHOOL'
        ? 'Class Teacher'
        : 'Faculty Coordinator'
      : 'Academic Coordinator';

  const handleAssign = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetFacId = facultyId || facultyList[0]?.id;
    if (!targetFacId) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await api('PUT', '/api/cohort-assignments', {
        semester,
        division: division.trim().toUpperCase(),
        faculty_id: targetFacId,
        assignment_role: role,
        department_id: departmentId || null,
        term_id: termId || null,
        effective_from: effectiveFrom || null,
        effective_to: effectiveTo || null,
      });
      await load();
      setSuccess('Assignment saved.');
      setTimeout(() => setSuccess(null), 3000);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (id: string) => {
    setBusy(true);
    setError(null);
    try {
      await api('DELETE', `/api/cohort-assignments/${id}`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card" style={{ marginTop: '1.25rem', padding: '1rem 1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.75rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <UserCheck size={17} color="var(--blue-600)" />
          <div>
            <div style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--gray-900)' }}>
              {roleLabel('CLASS_TEACHER')} &amp; Academic Coordinator Assignments
            </div>
            <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)' }}>
              Department &amp; term-scoped assignments with effective dates and replacement history
            </div>
          </div>
        </div>
        <button
          type="button"
          className={`btn btn-sm ${showHistory ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setShowHistory((v) => !v)}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
        >
          <History size={13} /> {showHistory ? 'Showing History' : 'Show History'}
        </button>
      </div>

      {canManage && facultyList.length > 0 && (
        <form
          onSubmit={(e) => void handleAssign(e)}
          style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))', gap: '0.5rem', marginBottom: '0.875rem' }}
        >
          <select
            className="form-input form-input-sm"
            value={role}
            onChange={(e) => setRole(e.target.value as AssignmentRole)}
          >
            <option value="CLASS_TEACHER">{roleLabel('CLASS_TEACHER')}</option>
            <option value="ACADEMIC_COORDINATOR">Academic Coordinator</option>
          </select>
          <select
            className="form-input form-input-sm"
            value={semester}
            onChange={(e) => setSemester(Number(e.target.value))}
          >
            {(currentInstitution?.institution_type === 'SCHOOL' ? [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] : [1, 2, 3, 4, 5, 6, 7, 8]).map((s) => (
              <option key={s} value={s}>
                {terms.cohortUnit} {s}
              </option>
            ))}
          </select>
          <input
            className="form-input form-input-sm"
            value={division}
            onChange={(e) => setDivision(e.target.value)}
            placeholder={terms.groupUnit}
            maxLength={10}
            required
          />
          <select
            className="form-input form-input-sm"
            value={departmentId}
            onChange={(e) => setDepartmentId(e.target.value)}
          >
            <option value="">Auto (faculty dept)</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          <select
            className="form-input form-input-sm"
            value={termId}
            onChange={(e) => setTermId(e.target.value)}
          >
            <option value="">All terms</option>
            {academicTerms.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
          <input
            type="date"
            className="form-input form-input-sm"
            value={effectiveFrom}
            onChange={(e) => setEffectiveFrom(e.target.value)}
            title="Effective from date"
          />
          <input
            type="date"
            className="form-input form-input-sm"
            value={effectiveTo}
            onChange={(e) => setEffectiveTo(e.target.value)}
            title="Effective to date (auto-expires after this date)"
          />
          <select
            className="form-input form-input-sm"
            value={facultyId || facultyList[0]?.id || ''}
            onChange={(e) => setFacultyId(e.target.value)}
          >
            {facultyList.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name} ({f.employee_id})
              </option>
            ))}
          </select>
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
            Save Assignment
          </button>
        </form>
      )}

      {error && (
        <div className="alert alert-danger" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>
          {error}
        </div>
      )}
      {success && (
        <div className="alert alert-success" style={{ marginBottom: '0.75rem', fontSize: '0.8rem' }}>
          {success}
        </div>
      )}

      <div className="table-scroll" style={{ maxHeight: 380 }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Role</th>
              <th>{terms.cohortUnit} / {terms.groupUnit}</th>
              <th>Department / Term</th>
              <th>Effective Window</th>
              <th>Assigned Staff</th>
              <th>Status</th>
              {canManage && <th style={{ textAlign: 'right' }}>Actions</th>}
            </tr>
          </thead>
          <tbody>
            {assignments.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 7 : 6} style={{ textAlign: 'center', color: 'var(--gray-400)', padding: '1.25rem' }}>
                  No cohort assignments found.
                </td>
              </tr>
            ) : (
              assignments.map((a) => (
                <tr key={a.id} style={a.ended_at ? { opacity: 0.68 } : undefined}>
                  <td>
                    <span className={`badge ${a.assignment_role === 'CLASS_TEACHER' ? 'badge-info' : 'badge-warning'}`}>
                      {roleLabel(a.assignment_role)}
                    </span>
                  </td>
                  <td style={{ fontWeight: 600 }}>
                    {terms.cohortUnit} {a.semester} · {a.division}
                  </td>
                  <td>
                    <div>{a.department_name || '—'}</div>
                    {a.term_name && <div style={{ fontSize: '0.7rem', color: 'var(--gray-500)' }}>{a.term_name}</div>}
                  </td>
                  <td style={{ fontSize: '0.75rem', color: 'var(--gray-600)' }}>
                    {a.effective_from || a.effective_to
                      ? `${a.effective_from || 'Start'} → ${a.effective_to || 'Open'}`
                      : 'Always'}
                  </td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{a.faculty_name}</div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>{a.faculty_employee_id} · {a.faculty_email}</div>
                  </td>
                  <td>
                    {a.replaced_by_id ? (
                      <span className="badge" style={{ background: 'var(--gray-100)', color: 'var(--gray-600)' }}>Replaced</span>
                    ) : a.ended_at ? (
                      <span className="badge" style={{ background: 'var(--gray-100)', color: 'var(--gray-600)' }}>Removed</span>
                    ) : a.is_active === false ? (
                      <span className="badge badge-warning">Inactive / Expired</span>
                    ) : (
                      <span className="badge badge-success">Active</span>
                    )}
                  </td>
                  {canManage && (
                    <td style={{ textAlign: 'right' }}>
                      {!a.ended_at && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          style={{ color: 'var(--red-600)' }}
                          disabled={busy}
                          onClick={() => void handleRemove(a.id)}
                          title="End assignment"
                        >
                          <Trash2 size={13} />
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
  );
};
