import React, { useEffect, useState } from 'react';
import { BookOpen, AlertTriangle } from 'lucide-react';
import { api } from '../../api/client';

interface TopicItem {
  id: string;
  topic: string;
  status: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED';
  notes: string | null;
  homework: string | null;
}

interface ChapterItem {
  chapter: string;
  total: number;
  completed: number;
  topics: TopicItem[];
}

interface SubjectProgress {
  subject_id: string;
  subject_code: string;
  subject_name: string;
  total_topics: number;
  completed_topics: number;
  completion_pct: number;
  chapters: ChapterItem[];
}

interface MissedTopic {
  topic: string;
  chapter: string;
  unit_number: number;
  subject_name: string;
  lecture_date: string;
  notes: string | null;
  homework: string | null;
}

export const StudentSyllabusCard: React.FC = () => {
  const [subjects, setSubjects] = useState<SubjectProgress[]>([]);
  const [missed, setMissed] = useState<MissedTopic[]>([]);

  useEffect(() => {
    api<{ subjects: SubjectProgress[]; missed_topics: MissedTopic[] }>('GET', '/api/syllabus/student-progress')
      .then((res) => {
        setSubjects(res.subjects.filter((s) => s.total_topics > 0));
        setMissed(res.missed_topics);
      })
      .catch(() => {});
  }, []);

  if (subjects.length === 0 && missed.length === 0) return null;

  return (
    <div className="card" style={{ marginTop: '1.25rem', padding: '1rem 1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: '0.75rem' }}>
        <BookOpen size={17} color="var(--blue-600)" />
        <strong style={{ fontSize: '0.95rem', color: 'var(--gray-900)' }}>Syllabus Progress &amp; Homework</strong>
      </div>

      {missed.length > 0 && (
        <div className="alert alert-warning" style={{ marginBottom: '0.875rem', flexDirection: 'column', alignItems: 'flex-start', gap: 4 }}>
          <div style={{ fontWeight: 700, fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: 5 }}>
            <AlertTriangle size={14} /> Topics Covered While You Were Absent ({missed.length})
          </div>
          <div style={{ fontSize: '0.75rem' }}>
            {missed.slice(0, 5).map((m, i) => (
              <div key={i}>
                <strong>{m.subject_name}</strong> ({m.lecture_date}): Unit {m.unit_number} · {m.topic}
                {m.homework ? ` — Homework: ${m.homework}` : ''}
              </div>
            ))}
          </div>
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '0.75rem' }}>
        {subjects.map((s) => (
          <div key={s.subject_id} style={{ border: '1px solid var(--gray-200)', borderRadius: 'var(--r-md)', padding: '0.75rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
              <strong style={{ fontSize: '0.85rem' }}>{s.subject_code} · {s.subject_name}</strong>
              <span style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--blue-600)' }}>{s.completion_pct}%</span>
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)', marginBottom: 8 }}>
              {s.completed_topics}/{s.total_topics} topics completed
            </div>
            {s.chapters.map((ch) => (
              <details key={ch.chapter} style={{ marginBottom: 4 }}>
                <summary style={{ fontSize: '0.76rem', fontWeight: 600, cursor: 'pointer' }}>
                  {ch.chapter} ({ch.completed}/{ch.total})
                </summary>
                <div style={{ paddingLeft: 12, marginTop: 4, display: 'flex', flexDirection: 'column', gap: 3 }}>
                  {ch.topics.map((t) => (
                    <div key={t.id} style={{ fontSize: '0.72rem', color: 'var(--gray-600)' }}>
                      <span className={`badge ${t.status === 'COMPLETED' ? 'badge-success' : t.status === 'IN_PROGRESS' ? 'badge-warning' : ''}`} style={{ marginRight: 5, fontSize: '0.62rem' }}>
                        {t.status.replace('_', ' ')}
                      </span>
                      {t.topic}
                      {t.notes && <div style={{ color: 'var(--gray-500)', marginLeft: 6 }}>Notes: {t.notes}</div>}
                      {t.homework && <div style={{ color: 'var(--blue-600)', marginLeft: 6 }}>HW: {t.homework}</div>}
                    </div>
                  ))}
                </div>
              </details>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
};
