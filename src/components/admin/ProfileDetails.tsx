import { useState } from 'react';
import { createPortal } from 'react-dom';
import { api, errorMessage } from '../../api/client';
import { fields, isDate, labelFor, type ProfileKind } from '../../utils/profileFields';

type Values = Record<string, string | number | null>;
export function ProfileDetails({ kind, id, name }: { kind: ProfileKind; id: string; name: string }) {
  const [values, setValues] = useState<Values | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = '/api/' + kind + '/' + encodeURIComponent(id) + '/details';
  async function open() {
    setError('');
    setBusy(true);
    try {
      setValues(await api<Values>('GET', path));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api('PUT', path, values);
      setValues(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button
        type="button"
        className="btn btn-secondary"
        style={{ marginLeft: 8, padding: '4px 8px' }}
        disabled={busy}
        aria-label={'Profile details for ' + name}
        onClick={open}
      >
        Details
      </button>
      {!values && error && <div role="alert">{error}</div>}
      {values &&
        createPortal(
          <div
            className="modal-overlay"
            onKeyDown={(e) => {
              if (!busy && e.key === 'Escape') setValues(null);
            }}
          >
            <form
              role="dialog"
              aria-modal="true"
              aria-label="Profile details"
              onSubmit={save}
              className="modal-content"
              style={{ maxWidth: 720, maxHeight: '90dvh', overflowY: 'auto', whiteSpace: 'normal' }}
            >
              <h2 style={{ fontSize: 20, marginBottom: 6 }}>{name}</h2>
              <p style={{ fontSize: 14, color: 'var(--text-muted)' }}>
                Optional administrative details. Clear a field to remove it.
              </p>
              <ProfileFields kind={kind} values={values} setValues={setValues} />
              {error && (
                <p role="alert" style={{ color: '#b42318' }}>
                  {error}
                </p>
              )}
              <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
                <button
                  className="btn btn-secondary"
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setError('');
                    setValues(null);
                  }}
                >
                  Cancel
                </button>
                <button className="btn btn-primary" disabled={busy}>
                  {busy ? 'Saving…' : 'Save details'}
                </button>
              </div>
            </form>
          </div>,
          document.body,
        )}
    </>
  );
}

function ProfileFields({
  kind,
  values,
  setValues,
}: {
  kind: ProfileKind;
  values: Values;
  setValues: (v: Values) => void;
}) {
  return (
    <>
      {Object.entries(
        kind === 'students'
          ? {
              Admission: fields.students.slice(0, 3),
              'Parent or guardian': fields.students.slice(3, 7),
              'Contact and emergency': fields.students.slice(7),
            }
          : {
              'Employment and qualifications': fields.faculty.slice(0, 6),
              'Contact and emergency': fields.faculty.slice(6),
            },
      ).map(([title, keys]) => (
        <fieldset key={title} style={{ border: 0, padding: 0, margin: '18px 0' }}>
          <legend style={{ fontWeight: 700, marginBottom: 10 }}>{title}</legend>
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit,minmax(min(100%,185px),1fr))',
              gap: 12,
            }}
          >
            {keys.map((k) => (
              <label
                key={k}
                style={{
                  fontSize: 13,
                  display: 'grid',
                  gap: 5,
                  gridColumn: k === 'address' ? '1/-1' : undefined,
                }}
              >
                {labelFor(k)}
                <input
                  className="form-input"
                  type={
                    isDate(k)
                      ? 'date'
                      : k.includes('phone')
                        ? 'tel'
                        : k.endsWith('email')
                          ? 'email'
                          : k === 'experience_years'
                            ? 'number'
                            : 'text'
                  }
                  min={k === 'experience_years' ? 0 : undefined}
                  max={k === 'experience_years' ? 90 : undefined}
                  maxLength={k === 'address' ? 400 : k.includes('phone') ? 25 : 120}
                  name={k}
                  value={values[k] ?? ''}
                  onChange={(e) => setValues({ ...values, [k]: e.target.value || null })}
                />
              </label>
            ))}
          </div>
        </fieldset>
      ))}
    </>
  );
}

export function OptionalProfile({ kind }: { kind: ProfileKind }) {
  const [values, setValues] = useState<Values>({});
  return (
    <details style={{ margin: '10px 0' }}>
      <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
        {kind === 'students'
          ? 'Admission, guardian and contact details'
          : 'Employment, qualifications and contact details'}{' '}
        (optional)
      </summary>
      <ProfileFields kind={kind} values={values} setValues={setValues} />
    </details>
  );
}
