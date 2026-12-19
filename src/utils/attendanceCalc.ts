import type { AcademicEvent, AcademicTerm, AttendancePolicy, AttendanceRecord, AttendanceSession, CollegeClass, ExtraClassSchedule } from '../types';

export function filterRecordsByTerm(
  records: AttendanceRecord[],
  term: AcademicTerm | null,
  sessions: AttendanceSession[],
  hasAnyTerms: boolean,
): AttendanceRecord[] {
  if (!term) return hasAnyTerms ? [] : records;
  const sessionTermById = new Map<string, string | null | undefined>();
  for (const s of sessions) sessionTermById.set(s.id, s.term_id);
  return records.filter((r) => {
    const tid = sessionTermById.get(r.session_id);
    if (tid) return tid === term.id;
    const day = (r.lecture_at || r.marked_at || '').slice(0, 10);
    return day >= term.start_date && day <= term.end_date;
  });
}

export function statusCredit(status: string, policy?: AttendancePolicy | null): number {
  if (status === 'PRESENT') return 1;
  if (status === 'HALF_DAY') return policy?.half_day_credit ?? 0.5;
  if (status === 'LATE') return policy?.late_credit ?? 1;
  if (status === 'EXCUSED') return (policy?.excused_counts_as_present ?? true) ? 1 : 0;
  return 0;
}

export const isAttendedStatus = (status: string, policy?: AttendancePolicy | null): boolean =>
  statusCredit(status, policy) > 0;

export function computeRecordSummary(
  records: AttendanceRecord[],
  threshold = 0.75,
  policy?: AttendancePolicy | null,
) {
  const conducted = records.length;
  const attendedRaw = records.reduce((sum, r) => sum + statusCredit(r.status, policy), 0);
  const attended = Math.round(attendedRaw * 100) / 100;
  const absent = Math.max(0, Math.round((conducted - attended) * 100) / 100);
  const metrics = calculateAttendanceMetrics(attended, conducted, threshold);
  return {
    conducted,
    attended,
    absent,
    pct: metrics.percentage,
    isLow: metrics.isLowAttendance,
  };
}

export interface AttendanceTrendPoint {
  date: string;
  conducted: number;
  attended: number;
  pct: number;
}

export function buildAttendanceTrends(
  records: AttendanceRecord[],
  maxPoints = 14,
  policy?: AttendancePolicy | null,
): AttendanceTrendPoint[] {
  const byDate = new Map<string, { conducted: number; attended: number }>();
  for (const r of records) {
    const day = (r.lecture_at || r.marked_at || '').slice(0, 10);
    if (!day) continue;
    const bucket = byDate.get(day) ?? { conducted: 0, attended: 0 };
    bucket.conducted += 1;
    bucket.attended += statusCredit(r.status, policy);
    byDate.set(day, bucket);
  }
  return Array.from(byDate.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(-maxPoints)
    .map(([date, { conducted, attended }]) => ({
      date,
      conducted,
      attended: Math.round(attended * 100) / 100,
      pct: conducted > 0 ? Math.round((attended / conducted) * 1000) / 10 : 100,
    }));
}

export interface CalculationResult {
  conducted: number;
  present: number;
  absent: number;
  excused: number;
  percentage: number;
  safeMisses: number;
  requiredAttend: number;
  isLowAttendance: boolean;
  message: string;
}

/**
 * Calculates attendance metrics including percentage and safe miss / catch-up targets.
 * Standard requirement: 75% attendance threshold (customizable).
 */
export function calculateAttendanceMetrics(
  present: number,
  totalConducted: number,
  threshold = 0.75
): CalculationResult {
  if (totalConducted <= 0) {
    return {
      conducted: 0,
      present: 0,
      absent: 0,
      excused: 0,
      percentage: 100,
      safeMisses: 0,
      requiredAttend: 0,
      isLowAttendance: false,
      message: 'No classes conducted yet.',
    };
  }

  const rawPercentage = (present / totalConducted) * 100;
  const percentage = Math.round(rawPercentage * 10) / 10;
  const absent = Math.max(0, totalConducted - present);

  if (present >= threshold * totalConducted - 1e-9) {
    // Largest k with present / (total + k) >= threshold  →  k = floor(present / threshold - total).
    // The small epsilon stops float error (e.g. 24 / 0.8 = 29.999…) from losing a class.
    const safeMisses = Math.floor(present / threshold - totalConducted + 1e-9);
    return {
      conducted: totalConducted,
      present,
      absent,
      excused: 0,
      percentage,
      safeMisses: Math.max(0, safeMisses),
      requiredAttend: 0,
      isLowAttendance: false,
      message:
        safeMisses > 0
          ? `You can safely miss ${safeMisses} more ${safeMisses === 1 ? 'class' : 'classes'} and stay at or above ${Math.round(threshold * 100)}%.`
          : `You are right on track at ${percentage}%. Do not miss any upcoming classes to stay at or above ${Math.round(threshold * 100)}%.`,
    };
  } else {
    if (threshold >= 1 - 1e-9) {
      return {
        conducted: totalConducted,
        present,
        absent,
        excused: 0,
        percentage,
        safeMisses: 0,
        requiredAttend: 0,
        isLowAttendance: true,
        message: `Your attendance is ${percentage}%, below the 100% requirement.`,
      };
    }
    // Smallest k with (present + k) / (total + k) >= threshold.
    const requiredAttend = Math.ceil((threshold * totalConducted - present) / (1 - threshold) - 1e-9);
    return {
      conducted: totalConducted,
      present,
      absent,
      excused: 0,
      percentage,
      safeMisses: 0,
      requiredAttend: Math.max(1, requiredAttend),
      isLowAttendance: true,
      message: `You need to attend the next ${requiredAttend} consecutive ${
        requiredAttend === 1 ? 'class' : 'classes'
      } without missing to reach ${Math.round(threshold * 100)}%.`,
    };
  }
}

export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH';

export interface SimulationResult {
  projectedPresent: number;
  projectedTotal: number;
  projectedPercentage: number;
  maxAchievablePercentage: number;
  classesNeeded: number;
  riskLevel: RiskLevel;
}

const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

/**
 * Estimates upcoming lectures over the next `weeksAhead` weeks for the given
 * classes, excluding holidays/events that affect attendance and adding
 * scheduled (not yet conducted) extra classes.
 */
export function estimateUpcomingLectures(
  classes: CollegeClass[],
  academicEvents: AcademicEvent[],
  extraClasses: ExtraClassSchedule[],
  weeksAhead = 4,
): { total: number; holidaysExcluded: number; extraIncluded: number } {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const end = new Date(today);
  end.setDate(end.getDate() + weeksAhead * 7);

  const classIds = new Set(classes.map((c) => c.id));
  const holidayDates = new Set<string>();
  for (const ev of academicEvents) {
    if (!ev.affects_attendance) continue;
    const cur = new Date(`${ev.start_date}T00:00:00`);
    const last = new Date(`${ev.end_date}T00:00:00`);
    while (cur <= last) {
      holidayDates.add(cur.toISOString().slice(0, 10));
      cur.setDate(cur.getDate() + 1);
    }
  }

  let scheduled = 0;
  let holidaysExcluded = 0;
  const cursor = new Date(today);
  cursor.setDate(cursor.getDate() + 1);
  while (cursor <= end) {
    const dayName = WEEKDAYS[cursor.getDay()];
    const dayIso = cursor.toISOString().slice(0, 10);
    const dayClasses = classes.filter(
      (c) => c.day_of_week.toLowerCase() === dayName.toLowerCase(),
    ).length;
    if (dayClasses > 0) {
      if (holidayDates.has(dayIso)) {
        holidaysExcluded += dayClasses;
      } else {
        scheduled += dayClasses;
      }
    }
    cursor.setDate(cursor.getDate() + 1);
  }

  const toLocalIso = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const todayIso = toLocalIso(today);
  const endIso = toLocalIso(end);
  const extraIncluded = extraClasses.filter(
    (ec) => !ec.is_conducted && classIds.has(ec.class_id) && ec.date >= todayIso && ec.date <= endIso,
  ).length;

  return {
    total: Math.max(0, scheduled + extraIncluded),
    holidaysExcluded,
    extraIncluded,
  };
}

/**
 * Simulates semester-end attendance given planned attendance out of upcoming lectures.
 */
export function simulateAttendance(
  present: number,
  conducted: number,
  upcomingLectures: number,
  plannedAttend: number,
  threshold = 0.75,
): SimulationResult {
  const clampedPlan = Math.max(0, Math.min(upcomingLectures, plannedAttend));
  const projectedPresent = present + clampedPlan;
  const projectedTotal = conducted + upcomingLectures;
  const projectedPercentage =
    projectedTotal > 0 ? Math.round((projectedPresent / projectedTotal) * 1000) / 10 : 100;
  const maxAchievablePercentage =
    projectedTotal > 0
      ? Math.round(((present + upcomingLectures) / projectedTotal) * 1000) / 10
      : 100;

  const base = calculateAttendanceMetrics(present, conducted, threshold);
  const targetPct = threshold * 100;
  let riskLevel: RiskLevel = 'LOW';
  if (projectedPercentage < targetPct) {
    riskLevel = 'HIGH';
  } else if (projectedPercentage < targetPct + 5) {
    riskLevel = 'MEDIUM';
  }

  return {
    projectedPresent,
    projectedTotal,
    projectedPercentage,
    maxAchievablePercentage,
    classesNeeded: base.requiredAttend,
    riskLevel,
  };
}
