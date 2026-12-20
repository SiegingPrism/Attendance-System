import type { InstitutionType } from '../types';

export interface InstitutionFeatures {
  isSchool: boolean;
  isCollege: boolean;
  /** College-only: lab/tutorial batch splits and enrollment management */
  showBatchesAndLabs: boolean;
  /** College-only: student self-scanning rolling QR codes in live lectures */
  showSelfQRScan: boolean;
  /** College-only: "what-if" safe bunk / classes-needed calculator */
  showBunkCalculator: boolean;
  /** School-only: prominent daily homeroom roll call workflow */
  showDailyRollCallFocus: boolean;
  /** College-only: official exam detention list & warning workflow */
  showExamDetention: boolean;
  /** College-only: official exam hall ticket / admit card modal */
  showHallTicket: boolean;
  /** College-only: independent theory/practical/tutorial eligibility rules */
  showComponentEligibility: boolean;
  /** School-only: prominent Parent Portal card & guardian-facing wording */
  emphasizeParentPortal: boolean;
}

export function getInstitutionFeatures(
  institutionType?: InstitutionType | string | null,
): InstitutionFeatures {
  const isSchool = institutionType === 'SCHOOL';
  return {
    isSchool,
    isCollege: !isSchool,
    showBatchesAndLabs: !isSchool,
    showSelfQRScan: !isSchool,
    showBunkCalculator: !isSchool,
    showDailyRollCallFocus: isSchool,
    showExamDetention: !isSchool,
    showHallTicket: !isSchool,
    showComponentEligibility: !isSchool,
    emphasizeParentPortal: isSchool,
  };
}
