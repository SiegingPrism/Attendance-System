import type { AttendanceSession, CollegeClass, ExtraClassSchedule, FacultySubstitution, LectureOverride } from '../types';

const DAY_NAMES: Array<[string, string]> = [
  ['sun', 'sunday'],
  ['mon', 'monday'],
  ['tue', 'tuesday'],
  ['wed', 'wednesday'],
  ['thu', 'thursday'],
  ['fri', 'friday'],
  ['sat', 'saturday'],
];

/** Return true if a class's day_of_week string applies to the given Date. */
export function matchesDayOfWeek(dayOfWeek: string | undefined | null, date: Date): boolean {
  const raw = (dayOfWeek || '').trim().toLowerCase();
  if (!raw) return false;
  if (raw === 'daily' || raw === 'today' || raw === 'everyday' || raw === 'all') return true;
  const [shortName, fullName] = DAY_NAMES[date.getDay()];
  return raw.includes(shortName) || raw.includes(fullName);
}

/** Parse the start time of a schedule string (e.g. "09:00 AM - 10:00 AM", "14:30") into minutes since midnight. */
export function parseStartMinutes(scheduleTime: string | undefined | null): number {
  const raw = (scheduleTime || '').trim();
  if (!raw) return 9999;
  const match = raw.match(/(\d{1,2}):(\d{2})\s*(am|pm)?/i);
  if (!match) return 9999;
  let hours = Number(match[1]);
  const mins = Number(match[2]);
  const meridiem = match[3]?.toLowerCase();
  if (meridiem === 'pm' && hours < 12) hours += 12;
  if (meridiem === 'am' && hours === 12) hours = 0;
  return hours * 60 + mins;
}

export interface FacultyTodayItem {
  cls: CollegeClass;
  startMinutes: number;
  timeLabel: string;
  roomLabel: string;
  isSubstitute: boolean;
  isExtraClass: boolean;
  extraTopic?: string;
  unfinishedSession: AttendanceSession | null;
  completedToday: boolean;
  cancelledOverride: LectureOverride | null;
  rescheduledOverride: LectureOverride | null;
  isNext: boolean;
}

export function buildFacultyTodayItems(params: {
  classes: CollegeClass[];
  extraClasses: ExtraClassSchedule[];
  substitutions: FacultySubstitution[];
  lectureOverrides?: LectureOverride[];
  sessions: AttendanceSession[];
  facultyId: string;
  now?: Date;
}): FacultyTodayItem[] {
  const { classes, extraClasses, substitutions, lectureOverrides = [], sessions, facultyId, now = new Date() } = params;
  const todayIso = new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
  const nowMinutes = now.getHours() * 60 + now.getMinutes();

  const todaySubClassIds = new Set(
    substitutions
      .filter((s) => s.substitute_faculty_id === facultyId && s.date === todayIso)
      .map((s) => s.class_id),
  );
  const todayExtrasByClass = new Map<string, ExtraClassSchedule>();
  for (const ex of extraClasses) {
    if (ex.faculty_id === facultyId && ex.date === todayIso && !ex.is_conducted) {
      todayExtrasByClass.set(ex.class_id, ex);
    }
  }
  const activeByClass = new Map<string, AttendanceSession>();
  const closedTodayClassIds = new Set<string>();
  for (const sess of sessions) {
    if (sess.status === 'ACTIVE') {
      activeByClass.set(sess.class_id, sess);
    } else if (sess.status === 'CLOSED' && sess.start_time.slice(0, 10) === todayIso) {
      closedTodayClassIds.add(sess.class_id);
    }
  }

  const items: FacultyTodayItem[] = [];
  for (const cls of classes) {
    const isOwner = cls.faculty_id === facultyId;
    const isSubstitute = todaySubClassIds.has(cls.id);
    const extra = todayExtrasByClass.get(cls.id);
    const unfinishedSession = activeByClass.get(cls.id) ?? null;
    const origOverride = lectureOverrides.find((o) => o.class_id === cls.id && o.original_date === todayIso) ?? null;
    const movedHereOverride =
      lectureOverrides.find((o) => o.class_id === cls.id && o.status === 'RESCHEDULED' && o.new_date === todayIso) ?? null;
    const matchesToday = isOwner && matchesDayOfWeek(cls.day_of_week, now);

    // Moved away from today to another date
    if (origOverride?.status === 'RESCHEDULED' && origOverride.new_date !== todayIso && !unfinishedSession && !movedHereOverride) {
      continue;
    }

    const canAccess = isOwner || isSubstitute;
    if (!matchesToday && !isSubstitute && !extra && !(isOwner && unfinishedSession) && !(canAccess && movedHereOverride)) {
      continue;
    }

    const cancelledOverride = origOverride?.status === 'CANCELLED' ? origOverride : null;
    const rescheduledOverride = movedHereOverride;
    const timeLabel = extra
      ? `${extra.start_time} - ${extra.end_time}`
      : rescheduledOverride?.new_schedule_time || cls.schedule_time || 'Scheduled Today';
    const roomLabel = extra?.room || rescheduledOverride?.new_room || cls.room || '';

    items.push({
      cls,
      startMinutes: parseStartMinutes(timeLabel),
      timeLabel,
      roomLabel,
      isSubstitute,
      isExtraClass: Boolean(extra),
      extraTopic: extra?.topic,
      unfinishedSession,
      completedToday: closedTodayClassIds.has(cls.id),
      cancelledOverride,
      rescheduledOverride,
      isNext: false,
    });
  }

  items.sort((a, b) => {
    if (a.unfinishedSession && !b.unfinishedSession) return -1;
    if (!a.unfinishedSession && b.unfinishedSession) return 1;
    if (Boolean(a.cancelledOverride) !== Boolean(b.cancelledOverride)) return a.cancelledOverride ? 1 : -1;
    return a.startMinutes - b.startMinutes;
  });

  // Highlight the next upcoming class that isn't completed or cancelled today.
  const candidate =
    items.find((it) => it.unfinishedSession) ||
    items.find((it) => !it.completedToday && !it.cancelledOverride && it.startMinutes >= nowMinutes - 30) ||
    items.find((it) => !it.completedToday && !it.cancelledOverride);
  if (candidate) {
    candidate.isNext = true;
  }

  return items;
}
