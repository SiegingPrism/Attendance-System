import assert from 'node:assert/strict';
import test from 'node:test';
import { buildClassMatrixData } from '../src/utils/exportUtils';
import { computeRecordSummary } from '../src/utils/attendanceCalc';
import type { AttendancePolicy, AttendanceRecord, Student } from '../src/types';

const student: Student = {
  id: 'stu-1',
  user_id: 'usr-1',
  name: 'Test Student',
  email: 'test@school.edu',
  roll_number: '01',
  enrollment_number: 'EN01',
  department_id: 'dept-1',
  semester: 5,
  division: 'A',
};

const policy: AttendancePolicy = {
  institution_id: 'inst-1',
  attendance_mode: 'DAILY',
  allow_half_day: true,
  half_day_credit: 0.48,
  late_grace_minutes: 10,
  late_credit: 1.0,
  excused_counts_as_present: true,
};

function rec(
  id: string,
  sessionId: string,
  status: AttendanceRecord['status'],
  lectureAt: string,
  markedAt = '2026-12-19T12:00:00',
): AttendanceRecord {
  return {
    id,
    session_id: sessionId,
    student_id: 'stu-1',
    class_id: 'cls-1',
    status,
    marked_at: markedAt,
    lecture_at: lectureAt,
    method: 'MANUAL',
  };
}

test('threshold rounding: 4.48 / 6 = 74.666...% is DEFAULTER at 75%', () => {
  const records: AttendanceRecord[] = [
    rec('r1', 's1', 'PRESENT', '2026-12-10T09:00:00'),
    rec('r2', 's2', 'PRESENT', '2026-12-11T09:00:00'),
    rec('r3', 's3', 'PRESENT', '2026-12-12T09:00:00'),
    rec('r4', 's4', 'PRESENT', '2026-12-13T09:00:00'),
    rec('r5', 's5', 'HALF_DAY', '2026-12-14T09:00:00'),
    rec('r6', 's6', 'ABSENT', '2026-12-15T09:00:00'),
  ];
  const summary = computeRecordSummary(records, 0.75, policy);
  assert.equal(summary.conducted, 6);
  assert.equal(summary.attended, 4.48);
  assert.equal(summary.pct, 74.7);
  assert.equal(summary.isLow, true);

  const { headers, rows } = buildClassMatrixData([student], records, policy, 0.75);
  assert.equal(rows.length, 1);
  const row = rows[0];
  assert.equal(row[headers.indexOf('Total Conducted')], 6);
  assert.equal(row[headers.indexOf('Present')], 4.48);
  assert.equal(row[headers.indexOf('Attendance %')], '74.7%');
  assert.equal(row[headers.indexOf('Eligibility')], 'DEFAULTER');
});

test('zero records exports 0 conducted, 0 present, — %, No attendance records', () => {
  const { headers, rows } = buildClassMatrixData([student], [], policy, 0.75);
  const row = rows[0];
  assert.equal(row[headers.indexOf('Total Conducted')], 0);
  assert.equal(row[headers.indexOf('Present')], 0);
  assert.equal(row[headers.indexOf('Attendance %')], '—');
  assert.equal(row[headers.indexOf('Eligibility')], 'No attendance records');
});

test('uses lecture_at instead of marked_at and distinguishes multiple sessions on the same date', () => {
  const records: AttendanceRecord[] = [
    rec('r1', 's1', 'PRESENT', '2026-12-10T09:00:00', '2026-12-19T12:00:00'),
    rec('r2', 's2', 'ABSENT', '2026-12-11T09:00:00', '2026-12-19T12:00:00'),
    rec('r3', 's3', 'HALF_DAY', '2026-12-12T09:00:00', '2026-12-19T12:00:00'),
    rec('r4', 's4', 'LATE', '2026-12-12T11:00:00', '2026-12-19T12:00:00'),
    rec('r5', 's5', 'EXCUSED', '2026-12-13T09:00:00', '2026-12-19T12:00:00'),
    rec('r6', 's6', 'PRESENT', '2026-12-14T09:00:00', '2026-12-19T12:00:00'),
  ];
  const { headers, rows } = buildClassMatrixData([student], records, policy, 0.75);
  const dateCols = headers.slice(3, headers.indexOf('Total Conducted'));
  assert.equal(dateCols.length, 6);
  // Two sessions on 12 Dec must have distinct labels
  assert.equal(new Set(dateCols).size, 6);
  assert.ok(dateCols[2].includes('#1'));
  assert.ok(dateCols[3].includes('#2'));
  assert.deepEqual(rows[0].slice(3, headers.indexOf('Total Conducted')), ['P', 'A', 'HD', 'L', 'E', 'P']);
});
