import { AttendanceStatus } from '../types';

export interface OfflineRollCallItem {
  id: string;
  class_id: string;
  date: string;
  topic: string;
  roster: Array<{ student_id: string; status: AttendanceStatus }>;
  queued_at: string;
}

const STORAGE_KEY = 'attendpulse_offline_roll_calls_v1';

export function getOfflineRollCalls(): OfflineRollCallItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as OfflineRollCallItem[]) : [];
  } catch {
    return [];
  }
}

export function enqueueOfflineRollCall(item: Omit<OfflineRollCallItem, 'id' | 'queued_at'>): OfflineRollCallItem {
  const entry: OfflineRollCallItem = {
    ...item,
    id: `offline-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    queued_at: new Date().toISOString(),
  };
  const next = [...getOfflineRollCalls(), entry];
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Ignore quota errors
  }
  return entry;
}

export function removeOfflineRollCall(id: string): void {
  const next = getOfflineRollCalls().filter((item) => item.id !== id);
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage errors
  }
}
