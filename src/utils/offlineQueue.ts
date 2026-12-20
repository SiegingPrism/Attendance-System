import { AttendanceStatus } from '../types';

export interface OfflineRollCallItem {
  id: string;
  request_id: string;
  class_id: string;
  date: string;
  topic: string;
  roster: Array<{ student_id: string; status: AttendanceStatus }>;
  batch_id?: string | null;
  component_type?: 'THEORY' | 'PRACTICAL' | 'TUTORIAL' | 'WORKSHOP';
  queued_at: string;
  last_error?: string;
}

const storageKey = (userId: string, institutionId = 'inst-default') =>
  `attendpulse_offline_roll_calls_v2:${institutionId}:${userId}`;

export function generateRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function getOfflineRollCalls(userId: string, institutionId = 'inst-default'): OfflineRollCallItem[] {
  if (!userId) return [];
  try {
    const raw = localStorage.getItem(storageKey(userId, institutionId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as OfflineRollCallItem[]) : [];
  } catch {
    return [];
  }
}

function writeQueue(
  userId: string,
  items: OfflineRollCallItem[],
  institutionId = 'inst-default',
): { ok: true } | { ok: false; error: string } {
  if (!userId) return { ok: false, error: 'No signed-in user for offline storage.' };
  try {
    const key = storageKey(userId, institutionId);
    const serialized = JSON.stringify(items);
    localStorage.setItem(key, serialized);
    if (localStorage.getItem(key) !== serialized) {
      return { ok: false, error: 'Browser storage did not persist the offline roll call.' };
    }
    return { ok: true };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'Browser storage is unavailable or full.',
    };
  }
}

export function enqueueOfflineRollCall(
  userId: string,
  item: Omit<OfflineRollCallItem, 'id' | 'queued_at'>,
  institutionId = 'inst-default',
): { ok: true; entry: OfflineRollCallItem } | { ok: false; error: string } {
  const entry: OfflineRollCallItem = {
    ...item,
    id: `offline-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    queued_at: new Date().toISOString(),
  };
  const next = [...getOfflineRollCalls(userId, institutionId), entry];
  const saved = writeQueue(userId, next, institutionId);
  if (!saved.ok) return saved;
  return { ok: true, entry };
}

export function removeOfflineRollCall(userId: string, id: string, institutionId = 'inst-default'): void {
  const next = getOfflineRollCalls(userId, institutionId).filter((item) => item.id !== id);
  writeQueue(userId, next, institutionId);
}

export function setOfflineRollCallError(
  userId: string,
  id: string,
  message: string,
  institutionId = 'inst-default',
): void {
  const next = getOfflineRollCalls(userId, institutionId).map((item) =>
    item.id === id ? { ...item, last_error: message } : item,
  );
  writeQueue(userId, next, institutionId);
}
