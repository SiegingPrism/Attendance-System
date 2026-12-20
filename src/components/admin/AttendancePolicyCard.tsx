import React, { useCallback, useEffect, useState } from 'react';
import { SlidersHorizontal } from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import type { AttendanceMode, AttendancePolicy } from '../../types';

export const AttendancePolicyCard: React.FC = () => {
  const [policy, setPolicy] = useState<AttendancePolicy | null>(null);
  const [mode, setMode] = useState<AttendanceMode>('LECTURE');
  const [allowHalfDay, setAllowHalfDay] = useState(false);
  const [halfDayCredit, setHalfDayCredit] = useState(0.5);
  const [graceMinutes, setGraceMinutes] = useState(10);
  const [lateCredit, setLateCredit] = useState(1.0);
  const [excusedCounts, setExcusedCounts] = useState(true);
  const [minTheory, setMinTheory] = useState(75);
  const [minPractical, setMinPractical] = useState(80);
  const [minTutorial, setMinTutorial] = useState(75);
  const [evalIndependently, setEvalIndependently] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const data = await api<AttendancePolicy>('GET', '/api/policies');
      setPolicy(data);
      setMode(data.attendance_mode);
      setAllowHalfDay(data.allow_half_day);
      setHalfDayCredit(data.half_day_credit);
      setGraceMinutes(data.late_grace_minutes);
      setLateCredit(data.late_credit);
      setExcusedCounts(data.excused_counts_as_present);
      setMinTheory(Math.round((data.min_theory_threshold ?? 0.75) * 100));
      setMinPractical(Math.round((data.min_practical_threshold ?? 0.80) * 100));
      setMinTutorial(Math.round((data.min_tutorial_threshold ?? 0.75) * 100));
      setEvalIndependently(Boolean(data.evaluate_components_independently));
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg('');
    setError('');
    try {
      const updated = await api<AttendancePolicy>('PUT', '/api/policies', {
        attendance_mode: mode,
        allow_half_day: allowHalfDay,
        half_day_credit: halfDayCredit,
        late_grace_minutes: graceMinutes,
        late_credit: lateCredit,
        excused_counts_as_present: excusedCounts,
        min_theory_threshold: Math.max(0, Math.min(100, minTheory)) / 100,
        min_practical_threshold: Math.max(0, Math.min(100, minPractical)) / 100,
        min_tutorial_threshold: Math.max(0, Math.min(100, minTutorial)) / 100,
        evaluate_components_independently: evalIndependently,
      });
      setPolicy(updated);
      setMsg('Attendance policy saved.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(e) => void handleSave(e)} className="card" style={{ padding: '1.25rem', display: 'grid', gap: '0.85rem', marginBottom: '1.25rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <SlidersHorizontal size={18} color="var(--blue-600)" />
          <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Attendance Mode &amp; Grace Policies</h3>
        </div>
        {policy?.updated_at && (
          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
            Updated {new Date(policy.updated_at).toLocaleString()}
          </span>
        )}
      </div>

      {error && <div style={{ fontSize: '0.8125rem', color: '#b91c1c', background: '#fef2f2', padding: '0.5rem 0.75rem', borderRadius: 6 }}>{error}</div>}
      {msg && <div style={{ fontSize: '0.8125rem', color: '#166534', background: '#dcfce7', padding: '0.5rem 0.75rem', borderRadius: 6 }}>{msg}</div>}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.75rem' }}>
        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Default Attendance Mode
          <select className="input" value={mode} onChange={(e) => setMode(e.target.value as AttendanceMode)}>
            <option value="LECTURE">Lecture-wise (College default)</option>
            <option value="PERIOD">Period-wise (School / Timetable)</option>
            <option value="DAILY">Daily Attendance (School default)</option>
          </select>
        </label>

        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Late Grace Period (minutes)
          <input type="number" min={0} max={120} className="input" value={graceMinutes} onChange={(e) => setGraceMinutes(Number(e.target.value))} />
        </label>

        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Late Arrival Credit
          <select className="input" value={lateCredit} onChange={(e) => setLateCredit(Number(e.target.value))}>
            <option value={1}>Full Credit (1.0)</option>
            <option value={0.5}>Half Credit (0.5)</option>
            <option value={0}>No Credit / Absent (0.0)</option>
          </select>
        </label>

        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Half-Day Credit
          <input
            type="number"
            min={0}
            max={1}
            step={0.1}
            disabled={!allowHalfDay}
            className="input"
            value={halfDayCredit}
            onChange={(e) => setHalfDayCredit(Number(e.target.value))}
          />
        </label>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem' }}>
        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Min Theory (%)
          <input type="number" min={0} max={100} className="input" value={minTheory} onChange={(e) => setMinTheory(Number(e.target.value))} />
        </label>
        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Min Practical / Lab (%)
          <input type="number" min={0} max={100} className="input" value={minPractical} onChange={(e) => setMinPractical(Number(e.target.value))} />
        </label>
        <label style={{ display: 'grid', gap: '0.25rem', fontSize: '0.8rem', fontWeight: 600 }}>
          Min Tutorial (%)
          <input type="number" min={0} max={100} className="input" value={minTutorial} onChange={(e) => setMinTutorial(Number(e.target.value))} />
        </label>
      </div>

      <div style={{ display: 'flex', gap: '1.5rem', flexWrap: 'wrap', fontSize: '0.8125rem' }}>
        <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', cursor: 'pointer' }}>
          <input type="checkbox" checked={evalIndependently} onChange={(e) => setEvalIndependently(e.target.checked)} />
          Evaluate Theory / Practical / Tutorial eligibility independently
        </label>
        <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', cursor: 'pointer' }}>
          <input type="checkbox" checked={allowHalfDay} onChange={(e) => setAllowHalfDay(e.target.checked)} />
          Allow Half-Day Attendance (<code>HALF_DAY</code>)
        </label>
        <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', cursor: 'pointer' }}>
          <input type="checkbox" checked={excusedCounts} onChange={(e) => setExcusedCounts(e.target.checked)} />
          Approved Leave / Excused counts as present
        </label>
      </div>

      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? 'Saving…' : 'Save Policy'}
        </button>
      </div>
    </form>
  );
};
