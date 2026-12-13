import React, { useState } from 'react';
import { calculateAttendanceMetrics, simulateAttendance } from '../../utils/attendanceCalc';
import { Calculator, AlertTriangle, CheckCircle, Sparkles } from 'lucide-react';

export interface SubjectPredictorOption {
  id: string;
  code: string;
  name: string;
  present: number;
  conducted: number;
  upcoming: number;
}

interface AttendanceCalculatorCardProps {
  present: number;
  conducted: number;
  defaultThreshold?: number;
  upcomingLectures?: number;
  holidaysExcluded?: number;
  extraIncluded?: number;
  subjects?: SubjectPredictorOption[];
}

export const AttendanceCalculatorCard: React.FC<AttendanceCalculatorCardProps> = ({
  present,
  conducted,
  defaultThreshold = 0.75,
  upcomingLectures = 0,
  holidaysExcluded = 0,
  extraIncluded = 0,
  subjects = [],
}) => {
  const [threshold, setThreshold] = useState(defaultThreshold);
  const [selectedScope, setSelectedScope] = useState<string>('ALL');

  const activeSubject = selectedScope === 'ALL' ? null : subjects.find((s) => s.id === selectedScope) ?? null;
  const activePresent = activeSubject ? activeSubject.present : present;
  const activeConducted = activeSubject ? activeSubject.conducted : conducted;
  const activeUpcoming = activeSubject ? activeSubject.upcoming : upcomingLectures;

  const [plannedOverride, setPlannedOverride] = useState<{ scope: string; value: number } | null>(null);
  const plannedAttend =
    plannedOverride && plannedOverride.scope === selectedScope
      ? Math.min(plannedOverride.value, activeUpcoming)
      : activeUpcoming;

  const metrics = calculateAttendanceMetrics(activePresent, activeConducted, threshold);
  const sim = simulateAttendance(activePresent, activeConducted, activeUpcoming, plannedAttend, threshold);

  const riskBadge =
    sim.riskLevel === 'HIGH'
      ? { label: 'High Risk', bg: 'var(--red-50, #fef2f2)', color: 'var(--red-600, #dc2626)' }
      : sim.riskLevel === 'MEDIUM'
        ? { label: 'Borderline', bg: 'var(--amber-50, #fffbeb)', color: 'var(--amber-600, #d97706)' }
        : { label: 'On Track', bg: 'var(--green-50, #f0fdf4)', color: 'var(--green-600, #16a34a)' };

  return (
    <div className="card">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', fontSize: '0.875rem', fontWeight: 700, color: 'var(--text-heading)' }}>
          <Calculator size={15} />
          What-If Attendance Predictor
        </div>
        <select
          className="form-select form-select-sm"
          style={{ width: 'auto' }}
          value={threshold}
          onChange={(e) => setThreshold(parseFloat(e.target.value))}
        >
          <option value={0.70}>70% target</option>
          <option value={0.75}>75% (required)</option>
          <option value={0.80}>80% target</option>
          <option value={0.85}>85% target</option>
        </select>
      </div>

      {subjects.length > 0 && (
        <div style={{ marginBottom: '0.75rem' }}>
          <select
            className="form-select form-select-sm"
            value={selectedScope}
            onChange={(e) => setSelectedScope(e.target.value)}
            aria-label="Select subject for predictor"
          >
            <option value="ALL">All Subjects (Overall)</option>
            {subjects.map((s) => (
              <option key={s.id} value={s.id}>
                {s.code} — {s.name}
              </option>
            ))}
          </select>
        </div>
      )}

      <div
        className={`alert ${metrics.isLowAttendance ? 'alert-danger' : 'alert-success'}`}
        style={{ padding: '0.75rem', marginBottom: '0.75rem' }}
      >
        {metrics.isLowAttendance
          ? <AlertTriangle size={14} style={{ flexShrink: 0 }} />
          : <CheckCircle size={14} style={{ flexShrink: 0 }} />}
        <div>
          <div style={{ fontWeight: 700, fontSize: '0.875rem' }}>
            {metrics.isLowAttendance
              ? `Attend next ${metrics.requiredAttend} classes`
              : `Safe to miss ${metrics.safeMisses} more`}
          </div>
          <div style={{ fontSize: '0.75rem', marginTop: 2, opacity: 0.85 }}>{metrics.message}</div>
        </div>
      </div>

      {activeUpcoming > 0 && (
        <div style={{ padding: '0.625rem 0.75rem', background: 'var(--bg-subtle)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border)', marginBottom: '0.75rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.375rem', fontSize: '0.75rem' }}>
            <span style={{ fontWeight: 600, color: 'var(--text-heading)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
              <Sparkles size={12} color="var(--blue-600)" /> Plan to attend: {plannedAttend} / {activeUpcoming}
            </span>
            <span style={{ padding: '0.125rem 0.45rem', borderRadius: 999, fontSize: '0.6875rem', fontWeight: 700, background: riskBadge.bg, color: riskBadge.color }}>
              {riskBadge.label}
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={activeUpcoming}
            value={plannedAttend}
            onChange={(e) => setPlannedOverride({ scope: selectedScope, value: Number(e.target.value) })}
            style={{ width: '100%', accentColor: 'var(--blue-600)' }}
            aria-label="Upcoming lectures planned to attend"
          />
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.6875rem', color: 'var(--text-muted)', marginTop: 2 }}>
            <span>Projected: <strong style={{ color: 'var(--text-heading)' }}>{sim.projectedPercentage}%</strong></span>
            <span>Max possible: <strong style={{ color: 'var(--text-heading)' }}>{sim.maxAchievablePercentage}%</strong></span>
          </div>
          {selectedScope === 'ALL' && (holidaysExcluded > 0 || extraIncluded > 0) && (
            <div style={{ fontSize: '0.65rem', color: 'var(--text-muted)', marginTop: 4 }}>
              4-week forecast{holidaysExcluded > 0 ? ` · ${holidaysExcluded} holiday classes excluded` : ''}{extraIncluded > 0 ? ` · +${extraIncluded} extra` : ''}
            </div>
          )}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
        {[
          { l: 'Attended / Total', v: `${activePresent} / ${activeConducted}` },
          { l: 'Current %', v: `${metrics.percentage}%` },
        ].map(({ l, v }) => (
          <div key={l} style={{ padding: '0.5rem 0.625rem', background: 'var(--bg-subtle)', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border)' }}>
            <div style={{ fontSize: '0.6875rem', color: 'var(--text-muted)', marginBottom: 2 }}>{l}</div>
            <div style={{ fontWeight: 700, fontSize: '0.875rem', color: 'var(--text-heading)' }}>{v}</div>
          </div>
        ))}
      </div>
    </div>
  );
};
