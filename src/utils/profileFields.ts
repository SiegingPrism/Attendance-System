import * as XLSX from 'xlsx';

export type ProfileKind = 'students' | 'faculty';
const contact = [
  'phone',
  'date_of_birth',
  'address',
  'emergency_contact_name',
  'emergency_contact_phone',
];
export const fields = {
  students: [
    'admission_date',
    'program',
    'academic_year',
    'guardian_name',
    'guardian_relationship',
    'guardian_phone',
    'guardian_email',
    ...contact,
  ],
  faculty: [
    'joining_date',
    'employment_type',
    'highest_qualification',
    'specialization',
    'experience_years',
    'office_room',
    ...contact,
  ],
};
const base = {
  students: [
    'name',
    'roll_number',
    'enrollment_number',
    'email',
    'semester',
    'division',
    'department_id',
  ],
  faculty: ['name', 'email', 'employee_id', 'department_id', 'designation'],
};
export const labelFor = (k: string) =>
  k === 'program'
    ? 'Program / stream'
    : k === 'experience_years'
      ? 'Years of experience'
      : k.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase());
export const isDate = (k: string) => k.endsWith('_date') || k === 'date_of_birth';

export function readDetails(kind: ProfileKind, row: Record<string, string>) {
  const entries = fields[kind]
    .filter((k) => row[k]?.trim())
    .map((k) => {
      let value = row[k].trim();
      if (isDate(k) && /^\d{4,5}$/.test(value)) value = XLSX.SSF.format('yyyy-mm-dd', Number(value));
      return [k, value];
    });
  return entries.length ? Object.fromEntries(entries) : undefined;
}

export function profileTemplate(kind: ProfileKind, departments: { id: string; name: string }[]) {
  const student = kind === 'students';
  const headers = [...base[kind], ...fields[kind]];
  const wb = XLSX.utils.book_new();
  const dept = departments[0]?.id || '';
  const example = student
    ? [
        'Aarav Patel',
        '01',
        'EN202601',
        'aarav@example.org',
        3,
        'A',
        dept,
        '2026-06-01',
        'Science',
        '2026-27',
        'Anita Patel',
        'Parent',
        '+91 0000000000',
        'anita@example.org',
        '',
        '2010-04-15',
      ]
    : [
        'Meera Rao',
        'meera@example.org',
        'EMP-101',
        dept,
        'Teacher',
        '2024-06-01',
        'Full-time',
        'MSc',
        'Mathematics',
        5,
        'B-201',
        '+91 0000000000',
      ];
  const sheet = XLSX.utils.aoa_to_sheet([headers]);
  sheet['!cols'] = headers.map((k) => ({ wch: Math.max(20, k.length + 5), z: '@' }));
  sheet['!autofilter'] = { ref: sheet['!ref']! };
  XLSX.utils.book_append_sheet(wb, sheet, student ? 'Students' : 'Faculty');
  const required = student
    ? ['name', 'roll_number', 'semester', 'division']
    : ['name', 'email', 'department_id'];
  const guide = XLSX.utils.aoa_to_sheet([
    [
      'AttendPulse • Import guide',
      'Enter one person per row on the first sheet. Keep these headers unchanged.',
    ],
    ['Department', 'Copy an ID from Departments. Semester and division also mean grade and section.'],
    ['Privacy', 'Only include contact details your institution needs. Share this file securely.'],
    ['Field', 'Format', 'Example'],
    ...headers.map((k, i) => [
      k,
      (required.includes(k) ? 'Required • ' : 'Optional • ') +
        (isDate(k)
          ? 'YYYY-MM-DD'
          : k.includes('phone')
            ? 'Text with country code, 7–15 digits'
            : k === 'experience_years'
              ? 'Whole years'
              : labelFor(k)),
      example[i] ?? '',
    ]),
  ]);
  guide['!cols'] = [{ wch: 32 }, { wch: 94 }, { wch: 36 }];
  XLSX.utils.book_append_sheet(wb, guide, 'Guide');
  const refs = XLSX.utils.aoa_to_sheet([
    ['department_id', 'Name'],
    ...departments.map((d) => [d.id, d.name]),
  ]);
  refs['!cols'] = [{ wch: 38 }, { wch: 44 }];
  XLSX.utils.book_append_sheet(wb, refs, 'Departments');
  XLSX.writeFile(wb, kind + '_template.xlsx');
}
export function profileFromForm(form: HTMLFormElement, kind: ProfileKind) {
  const data = new FormData(form);
  const entries = fields[kind].map((k) => [k, String(data.get(k) ?? '').trim()]).filter(([, v]) => v);
  return entries.length ? Object.fromEntries(entries) : undefined;
}
