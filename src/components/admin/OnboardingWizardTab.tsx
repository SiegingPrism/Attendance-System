import { readDetails, profileTemplate } from '../../utils/profileFields';
import React, { useCallback, useEffect, useState } from 'react';
import * as XLSX from 'xlsx';
import {
  CheckCircle2, Circle, Download, Palette, Plus, Rocket, RotateCcw, Sparkles, Building2, Upload, AlertTriangle, Trash2,
} from 'lucide-react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import type { Institution, InstitutionType } from '../../types';

interface CheckItem {
  id: string;
  label: string;
  done: boolean;
  required: boolean;
  detail: string;
}

interface BatchItem {
  id: string;
  entity_type: string;
  summary: string;
  created_at: string;
  rolled_back_at?: string | null;
}

interface OnboardingStatus {
  institution: Institution & { timezone?: string };
  checks: CheckItem[];
  readiness_score: number;
  launch_ready: boolean;
  blockers: string[];
  batches: BatchItem[];
}

function downloadTemplate(filename: string, headers: string[], sampleRow: Array<string | number>) {
  const ws = XLSX.utils.aoa_to_sheet([headers, sampleRow]);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, 'Template');
  XLSX.writeFile(wb, filename);
}

type ImportEntity = 'STUDENTS' | 'FACULTY' | 'SUBJECTS' | 'TIMETABLE';

interface ParsedImportRow {
  rowNum: number;
  raw: Record<string, string>;
  error?: string;
}

const REQUIRED_COLS: Record<ImportEntity, string[]> = {
  STUDENTS: ['name', 'roll_number', 'semester', 'division'],
  FACULTY: ['name', 'email', 'department_id'],
  SUBJECTS: ['name', 'code', 'department_id'],
  TIMETABLE: ['subject_code', 'faculty_email', 'semester', 'division', 'day_of_week', 'schedule_time'],
};

export const OnboardingWizardTab: React.FC = () => {
  const { refresh, departments, subjects, facultyList } = useAttendance();
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  const [importEntity, setImportEntity] = useState<ImportEntity>('STUDENTS');
  const [parsedRows, setParsedRows] = useState<ParsedImportRow[]>([]);
  const [importFileName, setImportFileName] = useState('');

  const [name, setName] = useState('');
  const [instType, setInstType] = useState<InstitutionType>('COLLEGE');
  const [address, setAddress] = useState('');
  const [primaryColor, setPrimaryColor] = useState('#2563eb');
  const [logoUrl, setLogoUrl] = useState('');
  const [timezone, setTimezone] = useState('UTC');
  const [thresholdPct, setThresholdPct] = useState(75);

  const [deptName, setDeptName] = useState('');
  const [deptCode, setDeptCode] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      const data = await api<OnboardingStatus>('GET', '/api/onboarding/status');
      setStatus(data);
      setName(data.institution.name ?? '');
      setInstType(data.institution.institution_type ?? 'COLLEGE');
      setAddress(data.institution.address ?? '');
      setPrimaryColor(data.institution.primary_color ?? '#2563eb');
      setLogoUrl(data.institution.logo_url ?? '');
      setTimezone(data.institution.timezone ?? 'UTC');
      setThresholdPct(Math.round((data.institution.min_attendance_threshold ?? 0.75) * 100));
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSaveBranding = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api('PATCH', '/api/onboarding/branding', {
        name: name.trim(),
        institution_type: instType,
        address: address.trim(),
        primary_color: primaryColor,
        timezone: timezone.trim() || 'UTC',
        min_attendance_threshold: Math.max(0.5, Math.min(1, thresholdPct / 100)),
      });
      await Promise.all([load(), refresh()]);
      setNotice('Institution branding and configuration saved.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleUploadLogo = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setError('Logo image must be 2 MB or smaller.');
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch('/api/onboarding/logo', {
        method: 'POST',
        credentials: 'include',
        body: fd,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || 'Failed to upload logo.');
      }
      const data = await res.json();
      setLogoUrl(data.logo_url || '');
      await Promise.all([load(), refresh()]);
      setNotice('Institution logo uploaded. It will now appear on the login page and navbar.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveLogo = async () => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api('DELETE', '/api/onboarding/logo');
      setLogoUrl('');
      await Promise.all([load(), refresh()]);
      setNotice('Institution logo removed.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAddDept = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api('POST', '/api/onboarding/departments', { name: deptName.trim(), code: deptCode.trim().toUpperCase() });
      setDeptName('');
      setDeptCode('');
      await Promise.all([load(), refresh()]);
      setNotice('Department added.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleStarterDepts = async () => {
    const preset = instType === 'SCHOOL'
      ? [
          { name: 'Primary Wing', code: 'PRI' },
          { name: 'Middle School', code: 'MID' },
          { name: 'High School Science', code: 'HSS' },
        ]
      : [
          { name: 'Computer Engineering', code: 'CE' },
          { name: 'Mechanical Engineering', code: 'ME' },
          { name: 'Information Technology', code: 'IT' },
        ];
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const res = await api<{ added: number; skipped: number }>('POST', '/api/onboarding/departments/bulk', { departments: preset });
      await Promise.all([load(), refresh()]);
      setNotice(`Added ${res.added} starter departments (${res.skipped} already existed).`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleLoadSample = async () => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api('POST', '/api/onboarding/sample-data');
      await Promise.all([load(), refresh()]);
      setNotice('Training sample data loaded. You can remove it anytime using Rollback below.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (batchId: string) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api('POST', `/api/onboarding/batches/${batchId}/rollback`);
      await Promise.all([load(), refresh()]);
      setNotice('Import batch rolled back.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleFileSelected = async (file: File | null) => {
    if (!file) return;
    setError('');
    setNotice('');
    setImportFileName(file.name);
    try {
      const buf = await file.arrayBuffer();
      const wb = XLSX.read(buf, { type: 'array', raw: true });
      const sheet = wb.Sheets[wb.SheetNames[0]];
      const rawRows = XLSX.utils.sheet_to_json<Record<string, unknown>>(sheet, { defval: '' });
      const seen = new Set<string>();
      const required = REQUIRED_COLS[importEntity];
      const next: ParsedImportRow[] = rawRows.map((obj, idx) => {
        const normalized: Record<string, string> = {};
        for (const [k, v] of Object.entries(obj)) {
          normalized[k.trim().toLowerCase()] = String(v ?? '').trim();
        }
        const missing = required.filter((col) => !normalized[col]);
        if (missing.length > 0) {
          return { rowNum: idx + 2, raw: normalized, error: `Missing: ${missing.join(', ')}` };
        }
        const dupKey = importEntity === 'STUDENTS'
          ? (normalized.enrollment_number || `${normalized.semester}-${normalized.division}-${normalized.roll_number}`).toLowerCase()
          : importEntity === 'FACULTY'
          ? normalized.email.toLowerCase()
          : importEntity === 'SUBJECTS'
          ? normalized.code.toLowerCase()
          : `${normalized.subject_code}-${normalized.day_of_week}-${normalized.schedule_time}-${normalized.division}`.toLowerCase();
        if (seen.has(dupKey)) {
          return { rowNum: idx + 2, raw: normalized, error: `Duplicate row key: ${dupKey}` };
        }
        seen.add(dupKey);
        return { rowNum: idx + 2, raw: normalized };
      });
      setParsedRows(next);
    } catch (err) {
      setError(errorMessage(err));
      setParsedRows([]);
    }
  };

  const handleDownloadErrors = () => {
    const bad = parsedRows.filter((r) => r.error);
    if (bad.length === 0) return;
    const out = bad.map((r) => ({ row: r.rowNum, error: r.error, ...r.raw }));
    const ws = XLSX.utils.json_to_sheet(out);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Errors');
    XLSX.writeFile(wb, `${importEntity.toLowerCase()}_import_errors.xlsx`);
  };

  const handleExecuteImport = async () => {
    const valid = parsedRows.filter((r) => !r.error).map((r) => r.raw);
    if (valid.length === 0) {
      setError('No valid rows to import.');
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      if (importEntity === 'STUDENTS') {
        const res = await api<{ added: number; updated: number }>('POST', '/api/students/import', {
          students: valid.map((r) => ({
            details: readDetails('students', r),
            name: r.name,
            roll_number: r.roll_number,
            enrollment_number: r.enrollment_number || undefined,
            email: r.email || undefined,
            semester: Number(r.semester) || 1,
            division: r.division.toUpperCase(),
            department_id: r.department_id || 'dept-ce',
          })),
        });
        setNotice(`Students imported: ${res.added} added, ${res.updated} updated.`);
      } else if (importEntity === 'FACULTY') {
        const res = await api<{ added: number; skipped: number }>('POST', '/api/faculty/bulk', {
          faculty: valid.map((r) => ({
            details: readDetails('faculty', r),
            name: r.name,
            email: r.email,
            employee_id: r.employee_id || undefined,
            department_id: r.department_id || 'dept-ce',
            designation: r.designation || 'Professor',
          })),
        });
        setNotice(`Faculty imported: ${res.added} added, ${res.skipped} skipped.`);
      } else if (importEntity === 'SUBJECTS') {
        const res = await api<{ added: number; skipped: number }>('POST', '/api/onboarding/subjects/bulk', {
          subjects: valid.map((r) => ({
            name: r.name,
            code: r.code.toUpperCase(),
            credits: Number(r.credits) || 3,
            semester: Number(r.semester) || 1,
            department_id: r.department_id,
          })),
        });
        setNotice(`Subjects imported: ${res.added} added, ${res.skipped} skipped.`);
      } else {
        const subByCode = new Map(subjects.map((s) => [s.code.trim().toUpperCase(), s.id]));
        const facByEmail = new Map(facultyList.map((f) => [f.email.trim().toLowerCase(), f.id]));
        const byFac = new Map<string, Array<Record<string, unknown>>>();
        const unresolved: string[] = [];
        for (const r of valid) {
          const sid = subByCode.get(r.subject_code.toUpperCase());
          const fid = facByEmail.get(r.faculty_email.toLowerCase());
          if (!sid || !fid) {
            unresolved.push(`${r.subject_code}/${r.faculty_email}`);
            continue;
          }
          const arr = byFac.get(fid) ?? [];
          arr.push({
            subject_id: sid,
            faculty_id: fid,
            semester: Number(r.semester) || 1,
            division: r.division.toUpperCase(),
            room: r.room || 'Room 101',
            schedule_time: r.schedule_time,
            day_of_week: r.day_of_week.toUpperCase(),
          });
          byFac.set(fid, arr);
        }
        if (unresolved.length > 0) {
          setError(`Unknown subject_code or faculty_email in: ${unresolved.slice(0, 5).join(', ')}`);
          setBusy(false);
          return;
        }
        let total = 0;
        for (const [fid, classes] of byFac.entries()) {
          const res = await api<{ count: number }>('POST', '/api/classes/bulk', { faculty_id: fid, classes });
          total += res.count;
        }
        setNotice(`Timetable imported: ${total} classes scheduled.`);
      }
      setParsedRows([]);
      setImportFileName('');
      await Promise.all([load(), refresh()]);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const validCount = parsedRows.filter((r) => !r.error).length;
  const errorCount = parsedRows.length - validCount;
  const score = status?.readiness_score ?? 0;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {error && (
        <div style={{ padding: '0.75rem 1rem', borderRadius: 8, background: '#fef2f2', border: '1px solid #fecaca', color: '#b91c1c', fontSize: '0.875rem' }}>
          {error}
        </div>
      )}
      {notice && (
        <div style={{ padding: '0.75rem 1rem', borderRadius: 8, background: '#dcfce7', border: '1px solid #bbf7d0', color: '#166534', fontSize: '0.875rem' }}>
          {notice}
        </div>
      )}

      {/* 1. Launch Readiness & Setup Completion Checklist */}
      <div className="card" style={{ padding: '1.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '0.75rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Rocket size={18} color="var(--blue-600)" />
            <h3 style={{ margin: 0, fontSize: '1.05rem', fontWeight: 700 }}>Institution Launch Readiness</h3>
          </div>
          <span style={{
            padding: '0.25rem 0.65rem', borderRadius: 999, fontSize: '0.8rem', fontWeight: 700,
            background: status?.launch_ready ? '#dcfce7' : '#fef3c7',
            color: status?.launch_ready ? '#166534' : '#92400e',
          }}>
            {score}% Complete · {status?.launch_ready ? 'Ready to Launch' : `${status?.blockers.length ?? 0} Required Remaining`}
          </span>
        </div>
        <div style={{ width: '100%', height: 8, borderRadius: 999, background: '#e2e8f0', overflow: 'hidden', marginBottom: '1rem' }}>
          <div style={{ width: `${score}%`, height: '100%', background: status?.launch_ready ? '#16a34a' : 'var(--blue-600)', transition: 'width 0.25s ease' }} />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: '0.55rem' }}>
          {(status?.checks ?? []).map((c) => (
            <div key={c.id} style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem', padding: '0.55rem 0.75rem', border: '1px solid var(--border)', borderRadius: 8, background: c.done ? '#f8fafc' : '#fff' }}>
              {c.done ? <CheckCircle2 size={16} color="#16a34a" style={{ marginTop: 2 }} /> : <Circle size={16} color="#94a3b8" style={{ marginTop: 2 }} />}
              <div>
                <div style={{ fontSize: '0.82rem', fontWeight: 600 }}>
                  {c.label} {c.required && !c.done && <span style={{ color: '#dc2626', fontSize: '0.7rem' }}>*Required</span>}
                </div>
                <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>{c.detail}</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* 2. Institution Profile, School/College Mode & Branding */}
      <form onSubmit={(e) => void handleSaveBranding(e)} className="card" style={{ padding: '1.25rem', display: 'grid', gap: '0.85rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <Palette size={18} color="var(--blue-600)" />
          <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Institution Branding &amp; Configuration</h3>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', flexWrap: 'wrap', padding: '0.85rem', borderRadius: 'var(--r-md)', background: 'var(--gray-50)', border: '1px solid var(--gray-200)' }}>
          <div
            style={{
              width: 68,
              height: 68,
              borderRadius: 'var(--r-md)',
              border: '1px dashed var(--gray-300)',
              background: '#fff',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              overflow: 'hidden',
              flexShrink: 0,
            }}
          >
            {logoUrl ? (
              <img src={logoUrl} alt={`${name || 'Institution'} logo`} style={{ width: '100%', height: '100%', objectFit: 'contain', padding: 4 }} />
            ) : (
              <Building2 size={24} color="var(--gray-400)" />
            )}
          </div>
          <div style={{ flex: 1, minWidth: 200 }}>
            <div style={{ fontSize: '0.875rem', fontWeight: 700, color: 'var(--gray-900)' }}>Institution Logo</div>
            <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)', marginTop: 2 }}>
              PNG, JPEG, or WebP (max 2 MB). Displayed on your login page and portal header.
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.5rem', flexWrap: 'wrap' }}>
              <label className="btn btn-secondary btn-sm" style={{ cursor: busy ? 'not-allowed' : 'pointer', margin: 0 }}>
                <Upload size={13} /> {logoUrl ? 'Replace Logo' : 'Upload Logo'}
                <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => void handleUploadLogo(e)} disabled={busy} style={{ display: 'none' }} />
              </label>
              {logoUrl && (
                <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => void handleRemoveLogo()}>
                  <Trash2 size={13} /> Remove
                </button>
              )}
            </div>
          </div>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.75rem' }}>
          <input required className="input" placeholder="Institution Name" value={name} onChange={(e) => setName(e.target.value)} />
          <select className="input" value={instType} onChange={(e) => setInstType(e.target.value as InstitutionType)}>
            <option value="COLLEGE">College Mode (Semesters / Divisions)</option>
            <option value="SCHOOL">School Mode (Grades / Sections)</option>
          </select>
          <input className="input" placeholder="Address" value={address} onChange={(e) => setAddress(e.target.value)} />
          <input className="input" placeholder="Timezone (e.g. Asia/Kolkata)" value={timezone} onChange={(e) => setTimezone(e.target.value)} />
          <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8125rem' }}>
            Brand Color:
            <input type="color" value={primaryColor} onChange={(e) => setPrimaryColor(e.target.value)} />
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8125rem' }}>
            Min Attendance (%):
            <input type="number" min={50} max={100} className="input" style={{ width: 80 }} value={thresholdPct} onChange={(e) => setThresholdPct(Number(e.target.value))} />
          </label>
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button type="submit" className="btn btn-primary" disabled={busy}>Save Configuration</button>
        </div>
      </form>

      {/* 3. Departments Setup */}
      <div className="card" style={{ padding: '1.25rem', display: 'grid', gap: '0.75rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Building2 size={18} color="var(--blue-600)" />
            <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Departments Setup</h3>
          </div>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void handleStarterDepts()}>
            <Plus size={14} /> Add {instType === 'SCHOOL' ? 'School' : 'College'} Starter Presets
          </button>
        </div>
        <form onSubmit={(e) => void handleAddDept(e)} style={{ display: 'grid', gridTemplateColumns: '2fr 1fr auto', gap: '0.5rem' }}>
          <input required className="input" placeholder="Department Name (e.g. Computer Engineering)" value={deptName} onChange={(e) => setDeptName(e.target.value)} />
          <input required className="input" placeholder="Code (e.g. CE)" value={deptCode} onChange={(e) => setDeptCode(e.target.value.toUpperCase())} />
          <button type="submit" className="btn btn-primary" disabled={busy}>Add Department</button>
        </form>
      </div>

      {/* 4. Downloadable Excel Templates & Bulk Upload Workflow */}
      <div className="card" style={{ padding: '1.25rem', display: 'grid', gap: '0.9rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <Download size={18} color="var(--blue-600)" />
          <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Excel Import Templates &amp; Bulk Upload</h3>
        </div>
        <p style={{fontSize: '0.85rem', color: 'var(--text-muted)'}}>
          Student and faculty templates include optional profile fields. Enter data on the first sheet.
          See Guide for examples and Departments for your institution’s IDs.
        </p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
          <button type="button" className="btn btn-secondary" onClick={() => profileTemplate('students', departments)}>
            <Download size={14} /> Students Template
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => profileTemplate('faculty', departments)}>
            <Download size={14} /> Faculty Template
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => downloadTemplate('subjects_template.xlsx', ['name', 'code', 'credits', 'semester', 'department_id'], ['Mathematics', 'MATH-101', 4, 3, 'dept-ce'])}>
            <Download size={14} /> Subjects Template
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => downloadTemplate('timetable_template.xlsx', ['subject_code', 'faculty_email', 'semester', 'division', 'room', 'schedule_time', 'day_of_week'], ['MATH-101', 'anita@school.edu', 3, 'A', 'Room 101', '09:00 AM - 10:00 AM', 'MON'])}>
            <Download size={14} /> Timetable Template
          </button>
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.6rem', alignItems: 'center', borderTop: '1px solid var(--border)', paddingTop: '0.85rem' }}>
          <select
            className="input"
            aria-label="Entity type to import"
            value={importEntity}
            onChange={(e) => { setImportEntity(e.target.value as ImportEntity); setParsedRows([]); setImportFileName(''); }}
          >
            <option value="STUDENTS">Import Students</option>
            <option value="FACULTY">Import Faculty</option>
            <option value="SUBJECTS">Import Subjects</option>
            <option value="TIMETABLE">Import Timetable</option>
          </select>
          <label className="btn btn-secondary" style={{ cursor: 'pointer' }}>
            <Upload size={14} /> {importFileName || 'Choose Excel / CSV'}
            <input
              type="file"
              accept=".xlsx,.xls,.csv"
              style={{ display: 'none' }}
              onChange={(e) => void handleFileSelected(e.target.files?.[0] ?? null)}
            />
          </label>
          {parsedRows.length > 0 && (
            <>
              <span style={{ fontSize: '0.8rem', color: '#166534', fontWeight: 600 }}>{validCount} valid</span>
              {errorCount > 0 && (
                <button type="button" className="btn btn-secondary" style={{ color: '#b45309', fontSize: '0.78rem' }} onClick={handleDownloadErrors}>
                  <AlertTriangle size={13} /> Download {errorCount} Error(s)
                </button>
              )}
              <button type="button" className="btn btn-primary" disabled={busy || validCount === 0} onClick={() => void handleExecuteImport()}>
                Import {validCount} Row(s)
              </button>
            </>
          )}
        </div>

        {parsedRows.length > 0 && (
          <div style={{ overflowX: 'auto', maxHeight: 220, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8 }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.78rem' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border)', textAlign: 'left', background: '#f8fafc' }}>
                  <th style={{ padding: '0.45rem' }}>Row</th>
                  <th style={{ padding: '0.45rem' }}>Status</th>
                  <th style={{ padding: '0.45rem' }}>Summary</th>
                </tr>
              </thead>
              <tbody>
                {parsedRows.slice(0, 50).map((r) => (
                  <tr key={r.rowNum} style={{ borderBottom: '1px solid var(--border)', background: r.error ? '#fef2f2' : '#fff' }}>
                    <td style={{ padding: '0.4rem 0.45rem' }}>{r.rowNum}</td>
                    <td style={{ padding: '0.4rem 0.45rem', fontWeight: 600, color: r.error ? '#b91c1c' : '#166534' }}>
                      {r.error ? r.error : 'Valid'}
                    </td>
                    <td style={{ padding: '0.4rem 0.45rem', color: 'var(--text-secondary)' }}>
                      {Object.values(r.raw).filter(Boolean).slice(0, 5).join(' · ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 5. Training / Sample-Data Mode & Rollback */}
      <div className="card" style={{ padding: '1.25rem', display: 'grid', gap: '0.85rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <Sparkles size={18} color="var(--blue-600)" />
              <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>Training Mode &amp; Import Rollback</h3>
            </div>
            <p style={{ margin: '0.2rem 0 0', fontSize: '0.8rem', color: 'var(--text-muted)' }}>
              Explore AttendPulse with an isolated sample dataset, or roll back recent onboarding batches.
            </p>
          </div>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void handleLoadSample()}>
            <Sparkles size={14} /> Load Sample Data
          </button>
        </div>
        {(status?.batches ?? []).length > 0 && (
          <div style={{ display: 'grid', gap: '0.45rem' }}>
            {(status?.batches ?? []).map((b) => (
              <div key={b.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.55rem 0.75rem', border: '1px solid var(--border)', borderRadius: 8, fontSize: '0.8125rem' }}>
                <div>
                  <strong>{b.entity_type}</strong> — {b.summary}
                  <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                    {new Date(b.created_at).toLocaleString()} {b.rolled_back_at ? '· Rolled back' : ''}
                  </div>
                </div>
                {!b.rolled_back_at && (
                  <button type="button" className="btn btn-secondary" style={{ padding: '0.25rem 0.55rem', fontSize: '0.75rem', color: '#b91c1c' }} disabled={busy} onClick={() => void handleRollback(b.id)}>
                    <RotateCcw size={13} /> Rollback
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
