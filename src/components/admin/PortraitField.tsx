import { useState } from 'react';
import { api, errorMessage } from '../../api/client';
import { useAttendance } from '../../context/AttendanceContext';
import type { Student } from '../../types';
import { cropThumbnail, detectFaces } from '../../utils/faceRecognitionEngine';

export type PortraitState = null
  | { consent: false; message: string; busy: boolean }
  | { consent: boolean; descriptor: number[]; preview: string };

async function readPortrait(file: File) {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 8 * 1024 * 1024) {
    throw new Error('Choose a JPEG, PNG or WebP file up to 8 MB.');
  }
  const image = await createImageBitmap(file).catch(() => {
    throw new Error('Cannot read this image. Try another photo.');
  });
  const canvas = document.createElement('canvas');
  try {
    const scale = Math.min(1, 1280 / Math.max(image.width, image.height));
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Image processing unavailable.');
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  } finally {
    image.close();
  }
  const faces = await detectFaces(canvas, { detector: 'accurate', maxFaces: 2 });
  if (faces.length !== 1) throw new Error('Choose a photo showing exactly one face.');
  const face = faces[0];
  if (!face.frontal || !face.descriptor || Math.min(face.box.width, face.box.height) < 80) {
    throw new Error('Use a closer photo with the student looking straight at the camera.');
  }
  return { consent: false, preview: cropThumbnail(canvas, face.box), descriptor: Array.from(face.descriptor) };
}

export function PortraitField({ value, onChange, disabled, optional }: {
  optional?: boolean;
  value: PortraitState;
  onChange: (v: PortraitState) => void;
  disabled: boolean;
}) {
  const busy = value && 'busy' in value && value.busy;
  const select = async (file: File) => {
    onChange({ consent: false, message: 'Checking portrait…', busy: true });
    try {
      onChange(await readPortrait(file));
    } catch (err) {
      onChange({ consent: false, message: errorMessage(err), busy: false });
    }
  };
  return (
    <div style={{ background: 'var(--blue-50)', borderRadius: 12, padding: 14, display: 'grid', gap: 8, fontSize: 13 }}>
      <label className="form-label">Face recognition photo{optional && ' (optional)'}
        <input style={{ display: 'block', marginTop: 8, width: '100%' }} type="file"
          accept="image/jpeg,image/png,image/webp" disabled={disabled || !!busy}
          onChange={e => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) void select(file);
          }} />
      </label>
      {!value && <span>One front-facing portrait · JPEG, PNG or WebP · up to 8 MB</span>}
      {value && 'message' in value && <span role={busy ? 'status' : 'alert'}>{value.message}</span>}
      {value && 'preview' in value && (
        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          <img width={72} height={72} style={{ borderRadius: 10 }} src={value.preview} alt="Detected face" />
          <label>
            <input type="checkbox" checked={value.consent} disabled={disabled}
              onChange={e => onChange({ ...value, consent: e.target.checked })} /> I confirm this is the correct student and have consent to enroll their face.
          </label>
        </div>
      )}
      <small>Only the face template is saved. The photo stays on this device.</small>
      {value && !busy && <button type="button" className="btn btn-secondary btn-sm" disabled={disabled}
        onClick={() => onChange(null)}>Remove photo</button>}
    </div>
  );
}

export function PortraitModal({ student, onClose }: { student: Student; onClose: () => void }) {
  const { refresh } = useAttendance();
  const [photo, setPhoto] = useState<PortraitState>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const save = async () => {
    if (!photo?.consent || saving) return;
    setSaving(true);
    setError('');
    try {
      await api('POST', `/api/students/${student.id}/portrait`, { descriptor: photo.descriptor, consent: true });
      setDone(true);
      setPhoto(null);
      await refresh().catch(() => setError('Saved. Reload the registry to update the status.'));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="modal-overlay">
      <div role="dialog" aria-modal="true" aria-label="Enroll from photo" className="modal-box" style={{ maxWidth: 460 }}>
        <div className="modal-head"><h3>{student.name}</h3><small>{student.enrollment_number}</small></div>
        <div className="modal-body">
          {done ? <p role="status">Face enrolled. The scanner can now recognize this student in their classes.</p> :
            <PortraitField value={photo} onChange={v => { setPhoto(v); setError(''); }} disabled={saving} />}
          {error && <p role="alert">{error}</p>}
        </div>
        <div className="modal-foot">
          <button className="btn btn-secondary" disabled={saving} onClick={onClose}>{done ? 'Done' : 'Cancel'}</button>
          {!done && <button className="btn btn-primary" disabled={saving || !photo?.consent} onClick={save}>
            {saving ? 'Saving…' : 'Enroll face'}
          </button>}
        </div>
      </div>
    </div>
  );
}
