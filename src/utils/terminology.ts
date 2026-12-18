import type { InstitutionType } from '../types';

export interface InstitutionTerminology {
  type: InstitutionType;
  institutionLabel: string;
  cohortUnit: string;
  cohortUnitPlural: string;
  groupUnit: string;
  groupUnitPlural: string;
  teacherLabel: string;
  teacherLabelPlural: string;
  periodLabel: string;
  lectureLabel: string;
  lectureLabelPlural: string;
}

export function getTerminology(institutionType?: InstitutionType | string | null): InstitutionTerminology {
  if (institutionType === 'SCHOOL') {
    return {
      type: 'SCHOOL',
      institutionLabel: 'School',
      cohortUnit: 'Grade',
      cohortUnitPlural: 'Grades',
      groupUnit: 'Section',
      groupUnitPlural: 'Sections',
      teacherLabel: 'Teacher',
      teacherLabelPlural: 'Teachers',
      periodLabel: 'Academic Year',
      lectureLabel: 'Period',
      lectureLabelPlural: 'Periods',
    };
  }
  return {
    type: 'COLLEGE',
    institutionLabel: 'College',
    cohortUnit: 'Semester',
    cohortUnitPlural: 'Semesters',
    groupUnit: 'Division',
    groupUnitPlural: 'Divisions',
    teacherLabel: 'Professor',
    teacherLabelPlural: 'Professors',
    periodLabel: 'Semester / Term',
    lectureLabel: 'Lecture',
    lectureLabelPlural: 'Lectures',
  };
}
