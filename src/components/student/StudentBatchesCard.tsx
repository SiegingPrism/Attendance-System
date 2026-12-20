import React, { useEffect, useState } from 'react';
import { FlaskConical } from 'lucide-react';
import { api } from '../../api/client';

interface StudentBatch {
  id: string;
  name: string;
  batch_type: string;
  subject_code: string;
  subject_name: string;
  faculty_name: string | null;
  room: string;
  day_of_week: string;
  schedule_time: string;
}

interface CompStat {
  conducted: number;
  attended: number;
  percentage: number;
}

interface Experiment {
  id: string;
  experiment_number: number;
  title: string;
  status: 'PENDING' | 'COMPLETED';
  conducted_date: string | null;
}

export const StudentBatchesCard: React.FC = () => {
  const [batches, setBatches] = useState<StudentBatch[]>([]);
  const [components, setComponents] = useState<Record<string, CompStat>>({});
  const [experiments, setExperiments] = useState<Experiment[]>([]);

  useEffect(() => {
    api<{ batches: StudentBatch[]; components: Record<string, CompStat>; experiments: Experiment[] }>('GET', '/api/batches/student-summary')
      .then((res) => {
        setBatches(res.batches);
        setComponents(res.components);
        setExperiments(res.experiments);
      })
      .catch(() => {});
  }, []);

  if (batches.length === 0 && Object.keys(components).length <= 1) return null;

  return (
    <div className="card" style={{ marginTop: '1.25rem', padding: '1rem 1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: '0.75rem' }}>
        <FlaskConical size={17} color="var(--blue-600)" />
        <strong style={{ fontSize: '0.95rem', color: 'var(--gray-900)' }}>Practical Batches &amp; Component Attendance</strong>
      </div>

      {Object.keys(components).length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '0.625rem', marginBottom: '0.875rem' }}>
          {Object.entries(components).map(([comp, stat]) => (
            <div key={comp} style={{ border: '1px solid var(--gray-200)', borderRadius: 'var(--r-md)', padding: '0.625rem 0.75rem' }}>
              <div style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--gray-500)', textTransform: 'uppercase' }}>{comp}</div>
              <div style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--blue-600)' }}>{stat.percentage}%</div>
              <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>{stat.attended}/{stat.conducted} classes</div>
            </div>
          ))}
        </div>
      )}

      {batches.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.625rem', marginBottom: experiments.length > 0 ? '0.75rem' : 0 }}>
          {batches.map((b) => (
            <div key={b.id} style={{ border: '1px solid var(--gray-200)', borderRadius: 'var(--r-md)', padding: '0.625rem 0.75rem', fontSize: '0.78rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong>{b.subject_code} · Batch {b.name}</strong>
                <span className="badge badge-info">{b.batch_type}</span>
              </div>
              <div style={{ color: 'var(--gray-600)', marginTop: 3 }}>{b.faculty_name || 'TBA'} · {b.room || 'Lab TBA'}</div>
              {(b.day_of_week || b.schedule_time) && (
                <div style={{ color: 'var(--gray-500)', fontSize: '0.72rem' }}>{b.day_of_week} {b.schedule_time}</div>
              )}
            </div>
          ))}
        </div>
      )}

      {experiments.length > 0 && (
        <div style={{ fontSize: '0.78rem' }}>
          <strong style={{ display: 'block', marginBottom: 4 }}>Experiments</strong>
          {experiments.map((ex) => (
            <div key={ex.id} style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 2 }}>
              <span className={`badge ${ex.status === 'COMPLETED' ? 'badge-success' : 'badge-warning'}`} style={{ fontSize: '0.62rem' }}>
                {ex.status}
              </span>
              <span>Exp {ex.experiment_number}: {ex.title}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
