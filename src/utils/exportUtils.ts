import { AttendancePolicy, Student, AttendanceRecord, CollegeClass, ExtraClassSchedule, LectureOverride, Subject } from '../types';
import { statusCredit } from './attendanceCalc';
import { localDateString } from './date';
import { matchesDayOfWeek, parseStartMinutes } from './scheduleUtils';

/**
 * Export generic data array to CSV file and trigger download in browser
 */
export function exportToCSV(filename: string, headers: string[], rows: (string | number)[][]) {
  const escapeCell = (val: string | number) => {
    const stringVal = String(val ?? '');
    if (stringVal.includes(',') || stringVal.includes('"') || stringVal.includes('\n')) {
      return `"${stringVal.replace(/"/g, '""')}"`;
    }
    return stringVal;
  };

  const csvContent = [
    headers.map(escapeCell).join(','),
    ...rows.map((row) => row.map(escapeCell).join(',')),
  ].join('\r\n');

  const blob = new Blob(['\uFEFF' + csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.setAttribute('href', url);
  link.setAttribute('download', `${filename.replace(/\s+/g, '_')}_${localDateString()}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

/**
 * Export a course-specific attendance matrix (students x dates) to CSV
 */
export function exportClassMatrixCSV(
  courseName: string,
  courseCode: string,
  enrolledStudents: Student[],
  classRecords: AttendanceRecord[],
  policy?: AttendancePolicy | null,
  minAttendanceThreshold = 0.75,
) {
  // Extract unique dates / session dates
  const dates = Array.from(
    new Set(
      classRecords.map((r) => {
        const d = new Date(r.marked_at);
        return isNaN(d.getTime())
          ? r.marked_at.split('T')[0]
          : d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
      })
    )
  ).slice(0, 30); // Up to 30 recent dates

  // Fallback if no records exist yet
  const dateColumns = dates.length > 0 ? dates : [new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })];

  const headers = [
    'Roll',
    'Enrollment',
    'Student Name',
    ...dateColumns,
    'Total Conducted',
    'Present',
    'Attendance %',
    'Eligibility',
  ];

  const rows = enrolledStudents.map((stu) => {
    const studentRecs = classRecords.filter((r) => r.student_id === stu.id);
    const total = studentRecs.length || 1;
    const presentCount = Math.round(studentRecs.reduce((sum, r) => sum + statusCredit(r.status, policy), 0) * 100) / 100;
    const pct = studentRecs.length > 0 ? Math.round((presentCount / total) * 100) : 100;

    const dateStatuses = dateColumns.map((dateStr) => {
      const match = studentRecs.find((r) => {
        const d = new Date(r.marked_at);
        const formatted = isNaN(d.getTime())
          ? r.marked_at.split('T')[0]
          : d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
        return formatted === dateStr;
      });
      if (!match) return '—';
      if (match.status === 'PRESENT') return 'P';
      if (match.status === 'LATE') return 'L';
      if (match.status === 'HALF_DAY') return 'HD';
      if (match.status === 'EXCUSED') return 'E';
      return 'A';
    });

    const thresholdPct = Math.round(minAttendanceThreshold * 1000) / 10;
    return [
      stu.roll_number,
      stu.enrollment_number,
      stu.name,
      ...dateStatuses,
      total,
      presentCount,
      `${pct}%`,
      studentRecs.length === 0 ? 'No attendance records' : pct >= thresholdPct ? 'ELIGIBLE' : 'DEFAULTER',
    ];
  });

  exportToCSV(`${courseCode}_${courseName}_Attendance_Matrix`, headers, rows);
}

function fmtIcsDate(dayIso: string, minutes: number): string {
  const clean = dayIso.replace(/-/g, '');
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return `${clean}T${String(h).padStart(2, '0')}${String(m).padStart(2, '0')}00`;
}

export function exportStudentTimetableICS(params: {
  classes: CollegeClass[];
  subjects: Subject[];
  lectureOverrides: LectureOverride[];
  extraClasses: ExtraClassSchedule[];
  daysAhead?: number;
}) {
  const { classes, subjects, lectureOverrides, extraClasses, daysAhead = 28 } = params;
  const subById = new Map(subjects.map((s) => [s.id, s] as const));
  const lines: string[] = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//AttendPulse//Student Timetable//EN',
  ];

  const today = new Date();
  const seen = new Set<string>();
  const addEvent = (uid: string, dayIso: string, timeStr: string, room: string, summary: string, desc: string) => {
    const startMin = parseStartMinutes(timeStr);
    const sMin = startMin < 24 * 60 ? startMin : 9 * 60;
    const eMin = Math.min(23 * 60 + 59, sMin + 60);
    lines.push(
      'BEGIN:VEVENT',
      `UID:${uid}@attendpulse`,
      `DTSTART:${fmtIcsDate(dayIso, sMin)}`,
      `DTEND:${fmtIcsDate(dayIso, eMin)}`,
      `SUMMARY:${summary.replace(/[\r\n]/g, ' ')}`,
      `LOCATION:${(room || 'Campus').replace(/[\r\n]/g, ' ')}`,
      `DESCRIPTION:${desc.replace(/[\r\n]/g, ' ')}`,
      'END:VEVENT',
    );
  };

  for (let i = 0; i < daysAhead; i++) {
    const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() + i);
    const dayIso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    for (const cls of classes) {
      const sub = subById.get(cls.subject_id);
      const label = `${sub?.code || 'CLASS'} ${sub?.name || 'Lecture'}`;
      const movedHere = lectureOverrides.find(
        (o) => o.class_id === cls.id && o.status === 'RESCHEDULED' && o.new_date === dayIso,
      );
      if (movedHere && !seen.has(`${cls.id}:${dayIso}`)) {
        seen.add(`${cls.id}:${dayIso}`);
        addEvent(
          `ov-${movedHere.id}`,
          dayIso,
          movedHere.new_schedule_time || cls.schedule_time,
          movedHere.new_room || cls.room,
          `${label} (Rescheduled)`,
          `Rescheduled from ${movedHere.original_date} ${movedHere.original_schedule_time || ''}${movedHere.reason ? ` - ${movedHere.reason}` : ''}`,
        );
        continue;
      }
      if (!matchesDayOfWeek(cls.day_of_week, d)) continue;
      const origOv = lectureOverrides.find((o) => o.class_id === cls.id && o.original_date === dayIso);
      if (origOv) continue;
      if (seen.has(`${cls.id}:${dayIso}`)) continue;
      seen.add(`${cls.id}:${dayIso}`);
      addEvent(`cls-${cls.id}-${dayIso}`, dayIso, cls.schedule_time, cls.room, label, `Semester ${cls.semester} Div ${cls.division}`);
    }
  }

  for (const ex of extraClasses) {
    if (ex.is_conducted) continue;
    const cls = classes.find((c) => c.id === ex.class_id);
    if (!cls) continue;
    const sub = subById.get(cls.subject_id);
    addEvent(`ex-${ex.id}`, ex.date, `${ex.start_time} - ${ex.end_time}`, ex.room, `${sub?.code || 'EXTRA'} ${ex.topic}`, ex.reason || 'Extra class');
  }

  lines.push('END:VCALENDAR');
  const blob = new Blob([lines.join('\r\n')], { type: 'text/calendar;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `AttendPulse_Timetable_${localDateString(today)}.ics`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
