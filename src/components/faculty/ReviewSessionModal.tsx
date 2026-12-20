import React, { useEffect, useMemo, useState } from 'react';
import { useAttendance } from '../../context/AttendanceContext';
import { api } from '../../api/client';
import { SessionProgressPanel } from './SessionProgressPanel';
import { AttendanceSession, AttendanceStatus } from '../../types';
import { errorMessage } from '../../api/client';
import { Camera, QrCode, Edit3, AlertCircle, CheckCircle2, Power, X } from 'lucide-react';

interface ReviewSessionModalProps {
  session: AttendanceSession | null;
  isOpen: boolean;
  pendingMarks?: boolean;
  onClose: () => void;
  onClosed?: (res: { present: number; marked_absent: number }) => void;
}

type ReviewFilter = 'ALL' | 'UNMARKED' | 'FACE' | 'QR' | 'MANUAL';

export const ReviewSessionModal: React.FC<ReviewSessionModalProps> = ({
  session,
  isOpen,
  pendingMarks = false,
  onClose,
  onClosed,
}) => {
  const {
    classes,
    subjects,
    records,
    getClassEnrolledStudents,
    manualUpdateAttendance,
    closeAttendanceSession,
    attendancePolicy,
  } = useAttendance();
  const statusChoices = attendancePolicy?.allow_half_day
    ? (['PRESENT', 'LATE', 'HALF_DAY', 'ABSENT', 'EXCUSED'] as const)
    : (['PRESENT', 'LATE', 'ABSENT', 'EXCUSED'] as const);

  const [filter, setFilter] = useState<ReviewFilter>('ALL');
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [batchMemberIds, setBatchMemberIds] = useState<Set<string> | null>(null);
  const [batchLoading, setBatchLoading] = useState(false);
  const [batchError, setBatchError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !session?.batch_id) {
      setBatchMemberIds(null);
      setBatchLoading(false);
      setBatchError(null);
      return;
    }
    let cancelled = false;
    setBatchMemberIds(null);
    setBatchLoading(true);
    setBatchError(null);
    const day = session.start_time.slice(0, 10);
    api<{ members: Array<{ student_id: string }> }>('GET', `/api/batches/${encodeURIComponent(session.batch_id)}/members?on_date=${day}`)
      .then((res) => {
        if (!cancelled) {
          setBatchMemberIds(new Set(res.members.map((m) => m.student_id)));
          setBatchLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setBatchMemberIds(null);
          setBatchError(errorMessage(err) || 'Could not load batch roster.');
          setBatchLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, session?.batch_id, session?.start_time]);

  const enrolled = useMemo(() => {
    if (!session) return [];
    const base = getClassEnrolledStudents(session.class_id, session.start_time.slice(0, 10));
    if (session.batch_id) {
      if (!batchMemberIds) return [];
      return base.filter((s) => batchMemberIds.has(s.id));
    }
    return base;
  }, [session, getClassEnrolledStudents, batchMemberIds]);

  const recordByStudent = useMemo(() => {
    const map = new Map<string, (typeof records)[number]>();
    if (!session) return map;
    for (const r of records) {
      if (r.session_id === session.id) map.set(r.student_id, r);
    }
    return map;
  }, [records, session]);

  if (!isOpen || !session) return null;

  const cls = classes.find((c) => c.id === session.class_id);
  const sub = subjects.find((s) => s.id === cls?.subject_id);

  let faceCount = 0;
  let qrCount = 0;
  let manualCount = 0;
  let unmarkedCount = 0;

  for (const stu of enrolled) {
    const rec = recordByStudent.get(stu.id);
    if (!rec) {
      unmarkedCount += 1;
    } else if (rec.method === 'FACE') {
      faceCount += 1;
    } else if (rec.method === 'QR') {
      qrCount += 1;
    } else {
      manualCount += 1;
    }
  }

  const visibleStudents = enrolled.filter((stu) => {
    const rec = recordByStudent.get(stu.id);
    if (filter === 'UNMARKED') return !rec;
    if (filter === 'FACE') return rec?.method === 'FACE';
    if (filter === 'QR') return rec?.method === 'QR';
    if (filter === 'MANUAL') return rec?.method === 'MANUAL';
    return true;
  });

  const isBusy = updatingId !== null || pendingMarks;

  const handleSetStatus = async (studentId: string, status: AttendanceStatus) => {
    if (updatingId || closing) return;
    setUpdatingId(studentId);
    setError(null);
    try {
      await manualUpdateAttendance(session.id, studentId, session.class_id, status);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setUpdatingId(null);
    }
  };

  const handleConfirmClose = async () => {
    if (closing || isBusy) return;
    setClosing(true);
    setError(null);
    try {
      const res = await closeAttendanceSession(session.id);
      onClosed?.(res);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setClosing(false);
    }
  };

  const handleKeepOpen = () => {
    if (closing) return;
    setError(null);
    onClose();
  };

  return (
    <div className="modal-overlay" onClick={handleKeepOpen} style={{ zIndex: 350 }}>
      <div className="modal-content" style={{ maxWidth: 780, width: '95%' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.875rem', paddingBottom: '0.75rem', borderBottom: '1px solid var(--border)' }}>
          <div>
            <div style={{ fontWeight: 700, fontSize: '1.0625rem', color: 'var(--text-heading)' }}>
              Review Attendance Before Closing
            </div>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 2 }}>
              {sub?.name || 'Class'} · Sem {cls?.semester}-{cls?.division} · {enrolled.length} enrolled students
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={handleKeepOpen} disabled={closing} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        {/* Summary breakdown */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: '0.5rem', marginBottom: '0.875rem' }}>
          {[
            { key: 'FACE' as const, label: 'Camera (Face)', count: faceCount, Icon: Camera, color: 'var(--blue-600)' },
            { key: 'QR' as const, label: 'QR Check-In', count: qrCount, Icon: QrCode, color: 'var(--green-600)' },
            { key: 'MANUAL' as const, label: 'Manual', count: manualCount, Icon: Edit3, color: 'var(--gray-700)' },
            { key: 'UNMARKED' as const, label: 'Unmarked', count: unmarkedCount, Icon: AlertCircle, color: unmarkedCount > 0 ? 'var(--amber-600)' : 'var(--green-600)' },
          ].map(({ key, label, count, Icon, color }) => (
            <button
              key={key}
              type="button"
              onClick={() => setFilter(filter === key ? 'ALL' : key)}
              style={{
                textAlign: 'left',
                padding: '0.625rem 0.75rem',
                borderRadius: 'var(--r-sm)',
                border: filter === key ? '1.5px solid var(--blue-600)' : '1px solid var(--border)',
                background: 'var(--bg-subtle)',
                cursor: 'pointer',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: '0.7rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                <Icon size={12} color={color} /> {label}
              </div>
              <div style={{ fontSize: '1.25rem', fontWeight: 800, color }}>{count}</div>
            </button>
          ))}
        </div>

        {/* Filter pills */}
        <div style={{ display: 'flex', gap: 6, marginBottom: '0.75rem', flexWrap: 'wrap' }}>
          {([
            ['ALL', `All (${enrolled.length})`],
            ['UNMARKED', `Unmarked (${unmarkedCount})`],
            ['FACE', `Camera (${faceCount})`],
            ['QR', `QR (${qrCount})`],
            ['MANUAL', `Manual (${manualCount})`],
          ] as const).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`btn btn-xs ${filter === key ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>

        {error && (
          <div className="alert alert-danger" style={{ marginBottom: '0.75rem', fontSize: '0.8125rem' }}>
            <AlertCircle size={15} style={{ flexShrink: 0 }} />
            <span>{error}</span>
          </div>
        )}

        <div className="table-wrap" style={{ maxHeight: 340, overflowY: 'auto', marginBottom: '1rem' }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Roll</th>
                <th>Student</th>
                <th>Current Status</th>
                <th>Method</th>
                <th style={{ textAlign: 'right' }}>Mark / Correct</th>
              </tr>
            </thead>
            <tbody>
              {visibleStudents.length === 0 ? (
                <tr>
                  <td colSpan={5} style={{ textAlign: 'center', padding: '1.5rem', color: 'var(--gray-400)' }}>
                    No students in this filter.
                  </td>
                </tr>
              ) : (
                visibleStudents.map((stu) => {
                  const rec = recordByStudent.get(stu.id);
                  const busy = updatingId === stu.id;
                  return (
                    <tr key={stu.id}>
                      <td style={{ fontWeight: 700 }}>{stu.roll_number}</td>
                      <td style={{ fontWeight: 600 }}>{stu.name}</td>
                      <td>
                        {!rec ? (
                          <span className="badge" style={{ background: 'var(--amber-50)', color: 'var(--amber-700)' }}>
                            Unmarked
                          </span>
                        ) : rec.status === 'PRESENT' ? (
                          <span className="badge badge-success">Present</span>
                        ) : rec.status === 'LATE' ? (
                          <span className="badge" style={{ background: 'var(--blue-50)', color: 'var(--blue-700)' }}>Late</span>
                        ) : rec.status === 'HALF_DAY' ? (
                          <span className="badge" style={{ background: 'var(--amber-50)', color: 'var(--amber-700)' }}>Half Day</span>
                        ) : rec.status === 'EXCUSED' ? (
                          <span className="badge badge-info">Excused</span>
                        ) : (
                          <span className="badge badge-danger">Absent</span>
                        )}
                      </td>
                      <td style={{ fontSize: '0.75rem', color: 'var(--gray-500)' }}>
                        {rec ? (rec.method === 'FACE' ? 'Camera' : rec.method === 'QR' ? 'QR' : 'Manual') : '—'}
                      </td>
                      <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                        {statusChoices.map((st) => {
                          const active = rec?.status === st;
                          return (
                            <button
                              key={st}
                              type="button"
                              disabled={busy || closing}
                              onClick={() => void handleSetStatus(stu.id, st)}
                              className={`btn btn-xs ${active ? 'btn-primary' : 'btn-ghost'}`}
                              style={{ marginLeft: 3, fontSize: '0.6875rem' }}
                            >
                              {st === 'PRESENT' ? 'Present' : st === 'LATE' ? 'Late' : st === 'HALF_DAY' ? 'Half Day' : st === 'ABSENT' ? 'Absent' : 'Excused'}
                            </button>
                          );
                        })}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {sub && <SessionProgressPanel sessionId={session.id} subjectId={sub.id} />}

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            {pendingMarks ? (
              <>
                <AlertCircle size={14} color="var(--blue-600)" />
                Waiting for in-flight camera mark to finish…
              </>
            ) : updatingId ? (
              <>
                <AlertCircle size={14} color="var(--blue-600)" />
                Saving attendance correction…
              </>
            ) : unmarkedCount > 0 ? (
              <>
                <AlertCircle size={14} color="var(--amber-600)" />
                {unmarkedCount} unmarked student(s) will be recorded Absent (or Excused if on approved leave).
              </>
            ) : (
              <>
                <CheckCircle2 size={14} color="var(--green-600)" />
                All enrolled students have been reviewed.
              </>
            )}
          </span>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button type="button" className="btn btn-secondary" onClick={handleKeepOpen} disabled={closing}>
              Keep Session Open
            </button>
            <button type="button" className="btn btn-danger" onClick={handleConfirmClose} disabled={closing || isBusy || batchLoading || Boolean(batchError)}>
              <Power size={14} /> {closing ? 'Closing…' : pendingMarks ? 'Syncing Camera…' : updatingId ? 'Saving…' : 'Confirm & End Session'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
