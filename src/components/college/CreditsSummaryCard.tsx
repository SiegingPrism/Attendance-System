import React, { useEffect, useState } from 'react';
import { Award } from 'lucide-react';
import { api } from '../../api/client';

interface CreditsSummary {
  total_credits: number;
  graded_credits: number;
  sgpa: number | null;
  subjects: Array<{
    subject_id: string;
    code: string;
    name: string;
    credits: number;
    avg_pct: number | null;
    grade: string;
    grade_point: number | null;
  }>;
}

export const CreditsSummaryCard: React.FC = () => {
  const [data, setData] = useState<CreditsSummary | null>(null);

  useEffect(() => {
    api<CreditsSummary>('GET', '/api/college/credits-summary')
      .then(setData)
      .catch(() => setData(null));
  }, []);

  if (!data || data.subjects.length === 0) return null;

  return (
    <div className="section" style={{ marginTop: '1.25rem' }}>
      <div className="section-head" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
        <div>
          <div className="section-title">
            <Award size={16} color="var(--blue-600)" /> Credits &amp; SGPA Snapshot
          </div>
          <div className="section-subtitle">
            Total Credits: <strong>{data.total_credits}</strong> · Graded: <strong>{data.graded_credits}</strong>
          </div>
        </div>
        <div style={{ padding: '0.35rem 0.85rem', borderRadius: 'var(--r-full)', background: 'var(--blue-50)', border: '1px solid var(--blue-200)', color: 'var(--blue-800)', fontWeight: 800, fontSize: '0.9rem' }}>
          SGPA: {data.sgpa !== null ? data.sgpa.toFixed(2) : '—'}
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.6rem' }}>
        {data.subjects.map((s) => (
          <div key={s.subject_id} style={{ padding: '0.7rem 0.85rem', borderRadius: 'var(--r-md)', border: '1px solid var(--gray-200)', background: '#fff' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem' }}>
              <span style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--gray-500)' }}>{s.code} · {s.credits} cr</span>
              <span style={{ fontSize: '0.8rem', fontWeight: 800, color: s.grade === 'F' ? 'var(--red-600)' : 'var(--blue-700)' }}>{s.grade}</span>
            </div>
            <div style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--gray-900)', marginTop: 2 }}>{s.name}</div>
          </div>
        ))}
      </div>
    </div>
  );
};
