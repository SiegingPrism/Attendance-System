import React, { useState, useRef } from 'react';
import * as XLSX from 'xlsx';
import { useAttendance } from '../../context/AttendanceContext';
import { X, Upload, FileSpreadsheet, Download, CheckCircle2, AlertCircle } from 'lucide-react';
import { IssuedCredentials, Credential } from '../common/IssuedCredentials';
import { errorMessage } from '../../api/client';

interface ImportFacultyModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: (msg: string) => void;
}

interface ParsedFacultyRow {
  name: string;
  email: string;
  department_id: string;
  designation?: string;
  employee_id?: string;
}

export const ImportFacultyModal: React.FC<ImportFacultyModalProps> = ({ isOpen, onClose, onSuccess }) => {
  const { departments, bulkImportFaculty } = useAttendance();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [rows, setRows] = useState<ParsedFacultyRow[]>([]);
  const [fileName, setFileName] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState<{ added: number; skipped: number; credentials: Credential[] } | null>(null);

  if (!isOpen) return null;

  const reset = () => {
    setRows([]);
    setFileName(null);
    setParseError(null);
    setResult(null);
  };

  const close = () => {
    if (importing) return;
    reset();
    onClose();
  };

  const downloadTemplate = () => {
    const csv = 'name,email,department_id,designation,employee_id\nDr. Meera Nair,meera.nair@college.edu,dept-ce,Associate Professor,EMP-120\nProf. Karan Verma,karan.verma@college.edu,dept-ce,Assistant Professor,\n';
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'faculty_import_template.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    setParseError(null);
    const file = e.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    try {
      const buf = await file.arrayBuffer();
      const wb = XLSX.read(buf, { type: 'array' });
      const ws = wb.Sheets[wb.SheetNames[0]];
      const raw = XLSX.utils.sheet_to_json<Record<string, unknown>>(ws, { defval: '' });
      const defaultDept = departments[0]?.id ?? 'dept-ce';
      const parsed: ParsedFacultyRow[] = [];
      for (const r of raw) {
        const norm: Record<string, string> = {};
        for (const [k, v] of Object.entries(r)) {
          norm[k.trim().toLowerCase()] = String(v ?? '').trim();
        }
        const name = norm.name || norm.full_name || '';
        const email = norm.email || '';
        if (!name || !email) continue;
        parsed.push({
          name,
          email,
          department_id: norm.department_id || norm.department || defaultDept,
          designation: norm.designation || undefined,
          employee_id: norm.employee_id || norm.emp_id || undefined,
        });
      }
      if (parsed.length === 0) {
        setParseError('No valid faculty rows found. Ensure "name" and "email" columns are present.');
      }
      setRows(parsed);
    } catch (err) {
      setParseError(errorMessage(err));
    }
  };

  const handleImport = async () => {
    if (rows.length === 0 || importing) return;
    setImporting(true);
    setParseError(null);
    try {
      const res = await bulkImportFaculty(rows);
      setResult({
        added: res.added,
        skipped: res.skipped,
        credentials: res.credentials.map((c) => ({
          name: c.name,
          loginId: c.login_id,
          email: c.email,
          password: c.temp_password,
        })),
      });
      onSuccess?.(`Imported ${res.added} faculty (${res.skipped} skipped).`);
    } catch (err) {
      setParseError(errorMessage(err));
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={close}>
      <div className="modal-box" style={{ maxWidth: 560 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <FileSpreadsheet size={18} color="var(--blue-600)" />
            <h2 style={{ margin: 0, fontSize: '1.0625rem', fontWeight: 700 }}>Bulk Import Faculty (CSV / Excel)</h2>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={close} disabled={importing} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="modal-body">
          {result ? (
            <>
              <div className="alert alert-success" style={{ marginBottom: '0.875rem' }}>
                <CheckCircle2 size={16} style={{ flexShrink: 0 }} />
                <span>Added <strong>{result.added}</strong> faculty members ({result.skipped} skipped as duplicates).</span>
              </div>
              {result.credentials.length > 0 && <IssuedCredentials credentials={result.credentials} />}
            </>
          ) : (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap', gap: 8 }}>
                <span style={{ fontSize: '0.8125rem', color: 'var(--text-muted)' }}>
                  Columns: <code>name</code>, <code>email</code>, <code>department_id</code>, <code>designation</code>, <code>employee_id</code>
                </span>
                <button type="button" className="btn btn-secondary btn-sm" onClick={downloadTemplate}>
                  <Download size={13} /> Sample CSV
                </button>
              </div>

              <input
                ref={fileInputRef}
                type="file"
                accept=".csv,.xlsx,.xls"
                onChange={handleFile}
                style={{ display: 'none' }}
              />
              <button
                type="button"
                className="btn btn-secondary"
                style={{ width: '100%', justifyContent: 'center', padding: '1rem', borderStyle: 'dashed' }}
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload size={16} /> {fileName ? `${fileName} (${rows.length} rows ready)` : 'Choose CSV or Excel file'}
              </button>

              {parseError && (
                <div className="alert alert-danger" style={{ marginTop: '0.75rem', fontSize: '0.8125rem' }}>
                  <AlertCircle size={15} style={{ flexShrink: 0 }} />
                  <span>{parseError}</span>
                </div>
              )}
            </>
          )}
        </div>

        <div className="modal-foot">
          <button className="btn btn-secondary" onClick={close} disabled={importing}>
            {result ? 'Done' : 'Cancel'}
          </button>
          {!result && (
            <button className="btn btn-primary" onClick={handleImport} disabled={rows.length === 0 || importing}>
              {importing ? 'Importing…' : `Import ${rows.length} Faculty`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
