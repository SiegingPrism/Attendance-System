import { ProfileDetails } from './ProfileDetails';
import React, { useCallback, useEffect, useState } from 'react';
import { useAttendance } from '../../context/AttendanceContext';
import { CollegeClass, Student } from '../../types';
import {
  FileSpreadsheet, FileText, GraduationCap, Users, Calendar, Settings, Layers,
  AlertTriangle, Download, Megaphone, Upload, Trash2, Search,
  Plus, Send, CheckCircle2, Edit2, BookOpen, Filter, X,
  ShieldAlert,
  KeyRound, History, RefreshCw, TrendingUp, ArrowUpCircle, Printer, Building2,
} from 'lucide-react';
import { api } from '../../api/client';
import { buildAttendanceTrends, computeRecordSummary, filterRecordsByTerm } from '../../utils/attendanceCalc';
import { findTimetableConflicts } from '../../utils/scheduleUtils';
import { exportToCSV } from '../../utils/exportUtils';
import { ImportStudentsModal } from './ImportStudentsModal';
import { ImportFacultyModal } from './ImportFacultyModal';
import { PromoteStudentsModal } from './PromoteStudentsModal';
import { DefaulterNoticeModal } from './DefaulterNoticeModal';
import { DetentionListModal } from './DetentionListModal';
import { DispatchWarningModal } from './DispatchWarningModal';
import { PortraitModal } from './PortraitField';
import { AddStudentModal } from './AddStudentModal';
import { AddFacultyModal } from './AddFacultyModal';
import { AdminClassTimetableModal } from './AdminClassTimetableModal';
import { ManageSubjectsModal } from './ManageSubjectsModal';
import { ImportTimetableModal } from '../faculty/ImportTimetableModal';
import { ManageStudentEnrollmentsModal } from './ManageStudentEnrollmentsModal';
import { AcademicCalendarModal } from '../common/AcademicCalendarModal';
import { RolesPermissionsTab } from './RolesPermissionsTab';
import { OnboardingWizardTab } from './OnboardingWizardTab';
import { AttendancePolicyCard } from './AttendancePolicyCard';
import { CohortAssignmentsCard } from './CohortAssignmentsCard';
import { FacultyLeaveTab } from './FacultyLeaveTab';
import { DocumentsTab } from './DocumentsTab';
import { ResultsTab } from './ResultsTab';
import { MonthlyReportsTab } from './MonthlyReportsTab';
import { SyllabusTab } from './SyllabusTab';
import { BatchesTab } from './BatchesTab';
import { ExamEligibilityTab } from './ExamEligibilityTab';
import { getTerminology } from '../../utils/terminology';
import { getInstitutionFeatures } from '../../utils/institutionFeatures';
import { ODApprovalPanel } from '../college/ODApprovalPanel';
import { SchoolDiaryPanel } from '../school/SchoolDiaryPanel';

export const AdminDashboard: React.FC = () => {
  const {
    students, facultyList, subjects, classes, records, sessions,
    addAnnouncement, minAttendanceThreshold, attendancePolicy, setMinAttendanceThreshold, resetStudentPassword,
    removeStudent, removeFaculty, removeClass, departments,
    academicTerms, activeTerm, createTerm, updateTerm, closeTerm, activateTerm,
    currentInstitution,
    permissions,
  } = useAttendance();
  const terms = getTerminology(currentInstitution?.institution_type);
  const features = getInstitutionFeatures(currentInstitution?.institution_type);
  const can = (perm: string) => permissions.length === 0 || permissions.includes(perm);

  const [activeTab, setActiveTab] = useState<'REPORTS' | 'STUDENTS' | 'FACULTY' | 'CLASSES' | 'BATCHES' | 'SYLLABUS' | 'EXAMS' | 'RESULTS' | 'MONTHLY' | 'DOCUMENTS' | 'TERMS' | 'ROLES' | 'SETUP' | 'AUDIT' | 'SETTINGS'>('REPORTS');
  const [isImportModalOpen, setIsImportModalOpen] = useState(false);
  const [isImportFacultyOpen, setIsImportFacultyOpen] = useState(false);
  const [isImportTimetableOpen, setIsImportTimetableOpen] = useState(false);
  const [isPromoteModalOpen, setIsPromoteModalOpen] = useState(false);
  const [auditLogs, setAuditLogs] = useState<Array<{
    id: string;
    actor_name: string;
    actor_role: string;
    action: string;
    student_id: string | null;
    session_id: string | null;
    old_status: string | null;
    new_status: string | null;
    reason: string | null;
    created_at: string;
  }>>([]);
  const [auditLoading, setAuditLoading] = useState(false);

  const loadAuditLogs = async () => {
    setAuditLoading(true);
    try {
      const res = await api<{ audit_logs: typeof auditLogs }>('GET', '/api/audit-logs');
      setAuditLogs(res.audit_logs);
    } catch {
      // handled by api client
    } finally {
      setAuditLoading(false);
    }
  };
  const [isAddStudentOpen, setIsAddStudentOpen] = useState(false);
  const [isDefaulterNoticeOpen, setIsDefaulterNoticeOpen] = useState(false);
  const [isDetentionModalOpen, setIsDetentionModalOpen] = useState(false);
  const [isCalendarOpen, setIsCalendarOpen] = useState(false);
  const [isDispatchModalOpen, setIsDispatchModalOpen] = useState(false);
  const [dispatchSuccessMsg, setDispatchSuccessMsg] = useState<string | null>(null);
  const [addStudentSuccessMsg, setAddStudentSuccessMsg] = useState<string | null>(null);
  const [adminToastMsg, setAdminToastMsg] = useState<string | null>(null);

  // Modals for faculty, timetable, subjects, and student enrollment
  const [isAddFacultyOpen, setIsAddFacultyOpen] = useState(false);
  const [isTimetableModalOpen, setIsTimetableModalOpen] = useState(false);
  const [editingClass, setEditingClass] = useState<CollegeClass | null>(null);
  const [preselectedFacultyId, setPreselectedFacultyId] = useState<string | undefined>(undefined);
  const [isManageSubjectsOpen, setIsManageSubjectsOpen] = useState(false);
  const [portraitStudent, setPortraitStudent] = useState<Student | null>(null);
  const [enrollingStudent, setEnrollingStudent] = useState<Student | null>(null);

  // Filters for Reports tab
  const [filterTerm, setFilterTerm] = useState<string>('ACTIVE');
  const [filterDepartment, setFilterDepartment] = useState<string>('ALL');
  const [filterSemester, setFilterSemester] = useState<string>('ALL');
  const [filterDivision, setFilterDivision] = useState<string>('ALL');
  const [filterSubject, setFilterSubject] = useState<string>('ALL');
  const [filterFromDate, setFilterFromDate] = useState<string>('');
  const [filterToDate, setFilterToDate] = useState<string>('');
  const [filterStatus, setFilterStatus] = useState<'ALL' | 'DEFAULTER' | 'ELIGIBLE'>('ALL');
  const [reportSearch, setReportSearch] = useState('');

  // Academic Term form state (Settings tab)
  const [termName, setTermName] = useState('');
  const [termStart, setTermStart] = useState('');
  const [termEnd, setTermEnd] = useState('');
  const [termActivate, setTermActivate] = useState(true);
  const [editingTermId, setEditingTermId] = useState<string | null>(null);
  const [editTermName, setEditTermName] = useState('');
  const [editTermStart, setEditTermStart] = useState('');
  const [editTermEnd, setEditTermEnd] = useState('');
  const [termBusy, setTermBusy] = useState(false);

  // Missed-session report state
  const [missedDays, setMissedDays] = useState(7);
  const [missedLoading, setMissedLoading] = useState(false);
  const [missedItems, setMissedItems] = useState<Array<{
    class_id: string;
    date: string;
    subject_name: string;
    subject_code: string;
    semester: number;
    division: string;
    schedule_time: string;
    room: string;
    faculty_id: string;
    faculty_name: string;
    faculty_email: string;
    is_substitute: boolean;
    status: 'UNCLOSED' | 'UNRECORDED';
  }>>([]);
  const [missedBusyKey, setMissedBusyKey] = useState<string | null>(null);

  const loadMissedSessions = useCallback(async (days = missedDays) => {
    setMissedLoading(true);
    try {
      const res = await api<{ items: typeof missedItems }>('GET', `/api/admin/missed-sessions?days=${days}`);
      setMissedItems(res.items);
    } catch {
      // handled by api client
    } finally {
      setMissedLoading(false);
    }
  }, [missedDays]);

  useEffect(() => {
    if (activeTab === 'REPORTS') {
      void loadMissedSessions(missedDays);
    }
  }, [activeTab, missedDays, loadMissedSessions]);

  useEffect(() => {
    if (
      (activeTab === 'BATCHES' && !features.showBatchesAndLabs) ||
      (activeTab === 'EXAMS' && !features.showComponentEligibility)
    ) {
      setActiveTab('REPORTS');
    }
  }, [activeTab, features.showBatchesAndLabs, features.showComponentEligibility]);

  const [studentSearch, setStudentSearch] = useState('');
  const [facultySearch, setFacultySearch] = useState('');
  const [classSemesterFilter, setClassSemesterFilter] = useState<string>('ALL');
  const [classDivisionFilter, setClassDivisionFilter] = useState<string>('ALL');
  const [classDayFilter, setClassDayFilter] = useState<string>('ALL');
  const [classSearch, setClassSearch] = useState('');

  const [announcementTitle, setAnnouncementTitle]     = useState('');
  const [announcementContent, setAnnouncementContent] = useState('');
  const [announcementCategory, setAnnouncementCategory] = useState<'GENERAL' | 'ACADEMIC' | 'ATTENDANCE' | 'ALERT'>('ATTENDANCE');

  const subjectClassIds =
    filterSubject === 'ALL'
      ? null
      : new Set(classes.filter((c) => c.subject_id === filterSubject).map((c) => c.id));

  const activeTermRecords = filterRecordsByTerm(records, activeTerm, sessions, academicTerms.length > 0);
  const selectedReportTerm =
    filterTerm === 'ACTIVE'
      ? activeTerm
      : filterTerm === 'ALL'
        ? null
        : academicTerms.find((t) => t.id === filterTerm) ?? null;
  const termScopedRecords =
    filterTerm === 'ALL'
      ? records
      : filterRecordsByTerm(records, selectedReportTerm, sessions, academicTerms.length > 0);

  const scopedRecords = termScopedRecords.filter((r) => {
    if (subjectClassIds && !subjectClassIds.has(r.class_id)) return false;
    const day = (r.lecture_at || r.marked_at || '').slice(0, 10);
    if (filterFromDate && day < filterFromDate) return false;
    if (filterToDate && day > filterToDate) return false;
    return true;
  });

  const overallStudentStats = students.map((stu) => {
    const rs = activeTermRecords.filter((r) => r.student_id === stu.id);
    const { conducted, attended, absent, pct, isLow } = computeRecordSummary(rs, minAttendanceThreshold, attendancePolicy);
    return { student: stu, total: conducted, present: attended, absent, pct, isLow: conducted > 0 && isLow };
  });

  const studentStats = students.map((stu) => {
    const rs = scopedRecords.filter((r) => r.student_id === stu.id);
    const { conducted, attended, absent, pct, isLow } = computeRecordSummary(rs, minAttendanceThreshold, attendancePolicy);
    return { student: stu, total: conducted, present: attended, absent, pct, isLow: conducted > 0 && isLow };
  });

  const filteredStudentStats = studentStats.filter(({ student: s, total, isLow }) => {
    if (filterDepartment !== 'ALL' && s.department_id !== filterDepartment) return false;
    if (filterSemester !== 'ALL' && s.semester.toString() !== filterSemester) return false;
    if (filterDivision !== 'ALL' && s.division !== filterDivision) return false;
    if (filterStatus === 'DEFAULTER' && (total === 0 || !isLow)) return false;
    if (filterStatus === 'ELIGIBLE' && (total === 0 || isLow)) return false;
    if (reportSearch.trim()) {
      const q = reportSearch.toLowerCase();
      if (!s.name.toLowerCase().includes(q) && !s.roll_number.toLowerCase().includes(q) && !s.enrollment_number.toLowerCase().includes(q)) {
        return false;
      }
    }
    return true;
  });

  const filteredStudentIds = new Set(filteredStudentStats.map((s) => s.student.id));
  const trendPoints = buildAttendanceTrends(
    scopedRecords.filter((r) => filteredStudentIds.has(r.student_id)),
    14,
    attendancePolicy,
  );
  const filteredSummary = computeRecordSummary(
    scopedRecords.filter((r) => filteredStudentIds.has(r.student_id)),
    minAttendanceThreshold,
    attendancePolicy,
  );
  const defaultersList = overallStudentStats.filter((s) => s.isLow);

  const overallSummary = computeRecordSummary(activeTermRecords, minAttendanceThreshold, attendancePolicy);
  const collegeAvg = activeTermRecords.length > 0 ? overallSummary.pct : 0;
  const defaulters = defaultersList.length;

  const timetableConflicts = findTimetableConflicts(classes);

  const handleExport = () => {
    const headers = ['Roll', 'Enrollment', 'Name', 'Department', 'Semester', 'Division', 'Total Conducted', 'Present', 'Absent', 'Attendance %', 'Status'];
    const rows = filteredStudentStats.map((s) => {
      const dept = departments.find((d) => d.id === s.student.department_id);
      return [
        s.student.roll_number,
        s.student.enrollment_number,
        s.student.name,
        dept?.name || 'Computer Engineering',
        s.student.semester,
        s.student.division,
        s.total,
        s.present,
        s.absent,
        s.total === 0 ? '—' : `${s.pct}%`,
        s.total === 0 ? 'No attendance records' : s.isLow ? 'DEFAULTER' : 'ELIGIBLE',
      ];
    });
    exportToCSV('College_Attendance_Report', headers, rows);
  };

  const handleExportPDF = () => {
    const esc = (v: unknown) =>
      String(v ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    const rowsHtml = filteredStudentStats
      .map((s) => {
        const dept = departments.find((d) => d.id === s.student.department_id);
        const pctCell = s.total === 0 ? '—' : `${s.pct}%`;
        const statusCell = s.total === 0 ? 'No records' : s.isLow ? 'Defaulter' : 'Eligible';
        return `<tr><td>${esc(s.student.roll_number)}</td><td>${esc(s.student.enrollment_number)}</td><td>${esc(s.student.name)}</td><td>${esc(dept?.code || 'CE')}</td><td>${esc(s.student.semester)}-${esc(s.student.division)}</td><td>${s.total}</td><td>${s.present}</td><td>${s.absent}</td><td>${pctCell}</td><td>${statusCell}</td></tr>`;
      })
      .join('');
    const win = window.open('', '_blank', 'width=960,height=720');
    if (!win) return;
    win.document.write(
      `<!doctype html><html><head><title>AttendPulse Attendance Report</title><style>body{font-family:system-ui,sans-serif;padding:24px;color:#111}h1{font-size:18px;margin:0 0 4px}p{font-size:12px;color:#555;margin:0 0 16px}table{width:100%;border-collapse:collapse;font-size:12px}th,td{border:1px solid #ddd;padding:6px 8px;text-align:left}th{background:#f5f7fa}</style></head><body><h1>AttendPulse — Attendance Report</h1><p>Generated ${esc(new Date().toLocaleString())} · Students: ${filteredStudentStats.length} · Threshold: ${Math.round(minAttendanceThreshold * 100)}%</p><table><thead><tr><th>Roll</th><th>Enrollment</th><th>Name</th><th>Dept</th><th>Batch</th><th>Conducted</th><th>Present</th><th>Absent</th><th>%</th><th>Status</th></tr></thead><tbody>${rowsHtml}</tbody></table></body></html>`,
    );
    win.document.close();
    win.focus();
    win.print();
  };

  const departmentAnalytics = departments.map((dept) => {
    const deptStudents = students.filter((s) => s.department_id === dept.id);
    const deptIds = new Set(deptStudents.map((s) => s.id));
    const deptRecords = scopedRecords.filter((r) => deptIds.has(r.student_id));
    const summary = computeRecordSummary(deptRecords, minAttendanceThreshold, attendancePolicy);
    const deptDefaulters = studentStats.filter((s) => deptIds.has(s.student.id) && s.total > 0 && s.isLow).length;
    return { dept, studentCount: deptStudents.length, ...summary, defaulters: deptDefaulters };
  });

  const handlePostAnnouncement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!announcementTitle.trim() || !announcementContent.trim()) return;
    await addAnnouncement(announcementTitle.trim(), announcementContent.trim(), announcementCategory);
    setAnnouncementTitle('');
    setAnnouncementContent('');
    setAdminToastMsg('Announcement published.');
    setTimeout(() => setAdminToastMsg(null), 4000);
  };

  return (
    <div>
      {/* ── Header ─────────────────────────────── */}
      <div className="page-header">
        <div className="page-header-left">
          <h1>Administration Console</h1>
          <p>
            Academic Year 2025–26 · {terms.institutionLabel}-wide attendance management and reporting
            {features.isSchool ? ' · Daily Roll-Call Mode' : ''}
          </p>
        </div>
        <div className="page-header-actions">
          {can('students.manage') && (
            <>
              <button className="btn btn-primary" onClick={() => setIsAddStudentOpen(true)}>
                <Plus size={14} /> Add Student
              </button>
              <button className="btn btn-secondary" onClick={() => setIsImportModalOpen(true)}>
                <Upload size={14} /> Import CSV / Excel
              </button>
            </>
          )}
          <button className="btn btn-secondary" onClick={() => setIsCalendarOpen(true)}>
            <Calendar size={14} /> Academic Calendar
          </button>
          <button className="btn btn-secondary" onClick={() => setIsDefaulterNoticeOpen(true)}>
            <AlertTriangle size={14} /> {features.isSchool ? 'Low Attendance Notice' : 'Defaulter Notice'}
          </button>
          {features.showExamDetention && (
            <button className="btn btn-secondary" onClick={() => setIsDetentionModalOpen(true)}>
              <ShieldAlert size={14} /> Exam Detention List
            </button>
          )}
          <button className="btn btn-secondary" onClick={handleExport}>
            <Download size={14} /> Export CSV
          </button>
        </div>
      </div>

      {/* Dynamic Notifications */}
      {adminToastMsg && (
        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '0.75rem 1rem',
          background: 'var(--green-50)',
          border: '1px solid var(--green-200)',
          borderRadius: 'var(--r-md)',
          color: 'var(--green-700)',
          fontSize: '0.875rem',
          fontWeight: 500,
          marginBottom: '1rem',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <CheckCircle2 size={16} color="var(--green-600)" />
            <span>{adminToastMsg}</span>
          </div>
          <button
            onClick={() => setAdminToastMsg(null)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--green-600)', display: 'flex' }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {addStudentSuccessMsg && (
        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '0.75rem 1rem',
          background: 'var(--green-50)',
          border: '1px solid var(--green-200)',
          borderRadius: 'var(--r-md)',
          color: 'var(--green-700)',
          fontSize: '0.875rem',
          fontWeight: 500,
          marginBottom: '1rem',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <CheckCircle2 size={16} color="var(--green-600)" />
            <span>{addStudentSuccessMsg}</span>
          </div>
          <button
            onClick={() => setAddStudentSuccessMsg(null)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--green-600)', display: 'flex' }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {dispatchSuccessMsg && (
        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '0.75rem 1rem',
          background: 'var(--blue-50)',
          border: '1px solid var(--blue-200)',
          borderRadius: 'var(--r-md)',
          color: 'var(--blue-700)',
          fontSize: '0.875rem',
          fontWeight: 500,
          marginBottom: '1rem',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <CheckCircle2 size={16} color="var(--blue-600)" />
            <span>{dispatchSuccessMsg}</span>
          </div>
          <button
            onClick={() => setDispatchSuccessMsg(null)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--blue-600)', display: 'flex' }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* ══════════════════════════════════════════
          SECTION 1 — KPI ROW
      ══════════════════════════════════════════ */}
      <div className="grid-4" style={{ marginBottom: '1.25rem' }}>
        {[
          { label: 'Enrolled Students', value: students.length,   sub: currentInstitution?.name ?? 'Active Workspace', accent: 'var(--blue-600)',  bg: 'var(--blue-50)',  bdr: 'var(--blue-100)' },
          { label: terms.teacherLabelPlural, value: facultyList.length, sub: 'Active staff',             accent: 'var(--gray-800)', bg: 'var(--gray-50)', bdr: 'var(--gray-200)' },
          { label: `${terms.institutionLabel} Avg.`, value: `${collegeAvg}%`,  sub: `${subjects.length} subjects tracked`,  accent: collegeAvg >= 75 ? 'var(--green-600)' : 'var(--amber-600)', bg: collegeAvg >= 75 ? 'var(--green-50)' : 'var(--amber-50)', bdr: collegeAvg >= 75 ? 'var(--green-200)' : 'var(--amber-200)' },
          { label: `${features.isSchool ? 'Low Attendance' : 'Defaulters'} (<${Math.round(minAttendanceThreshold * 100)}%)`, value: defaulters, sub: features.isSchool ? 'parent follow-up advised' : 'exam eligibility at risk', accent: defaulters > 0 ? 'var(--red-600)' : 'var(--green-600)', bg: defaulters > 0 ? 'var(--red-50)' : 'var(--green-50)', bdr: defaulters > 0 ? 'var(--red-200)' : 'var(--green-200)' },
        ].map((k, i) => (
          <div key={i} style={{ background: k.bg, border: `1px solid ${k.bdr}`, borderRadius: 'var(--r-lg)', padding: '1.125rem 1.25rem', display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
            <span style={{ fontSize: '0.75rem', fontWeight: 600, color: k.accent, textTransform: 'uppercase', letterSpacing: '0.05em' }}>{k.label}</span>
            <span style={{ fontSize: '2rem', fontWeight: 800, color: k.accent, letterSpacing: '-0.04em', lineHeight: 1 }}>{k.value}</span>
            <span style={{ fontSize: '0.75rem', color: 'var(--gray-400)' }}>{k.sub}</span>
          </div>
        ))}
      </div>

      {/* ══════════════════════════════════════════
          SECTION 2 — TAB BODY
      ══════════════════════════════════════════ */}
      <div className="section">
        {/* Tab nav */}
        <div className="tab-list" style={{ marginBottom: '1.5rem' }}>
          {([
            { id: 'REPORTS',  label: 'Attendance Reports', Icon: FileSpreadsheet, show: can('reports.view') },
            { id: 'STUDENTS', label: 'Students',           Icon: GraduationCap,   show: can('students.view') },
            { id: 'FACULTY',  label: terms.teacherLabelPlural, Icon: Users,       show: can('faculty.view') },
            { id: 'CLASSES',  label: 'Classes & Timetable',Icon: Calendar,        show: can('classes.view') },
            { id: 'BATCHES',  label: 'Batches & Labs',     Icon: Layers,          show: can('classes.view') && features.showBatchesAndLabs },
            { id: 'SYLLABUS', label: 'Syllabus',           Icon: BookOpen,        show: can('classes.view') },
            { id: 'EXAMS',    label: 'Exams & Eligibility',Icon: ShieldAlert,     show: can('reports.view') && features.showComponentEligibility },
            { id: 'RESULTS',  label: 'Results',            Icon: GraduationCap,   show: can('reports.view') },
            { id: 'MONTHLY',  label: 'Monthly Reports',    Icon: Send,            show: can('reports.view') },
            { id: 'DOCUMENTS',label: 'Documents',          Icon: FileText,        show: can('students.manage') || can('faculty.manage') || can('settings.manage') },
            { id: 'TERMS',    label: `Academic ${terms.periodLabel.split(' ')[0]}s`, Icon: Calendar, show: can('terms.manage') },
            { id: 'ROLES',    label: 'Roles & Access',     Icon: ShieldAlert,     show: can('roles.manage') },
            { id: 'SETUP',    label: 'Setup Wizard',       Icon: Settings,        show: can('settings.manage') },
            { id: 'AUDIT',    label: 'Audit Logs',         Icon: History,         show: can('audit.view') },
            { id: 'SETTINGS', label: 'Rules & Notices',    Icon: Settings,        show: can('settings.manage') },
          ] as const).filter((t) => t.show).map(({ id, label, Icon }) => (
            <button
              key={id}
              className={`tab-btn${activeTab === id ? ' active' : ''}`}
              onClick={() => {
                setActiveTab(id);
                if (id === 'AUDIT') void loadAuditLogs();
              }}
            >
              <Icon size={14} /> {label}
            </button>
          ))}
        </div>

        {/* ── REPORTS ── */}
        {activeTab === 'REPORTS' && (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
              <div>
                <div style={{ fontWeight: 700, color: 'var(--gray-900)' }}>Comprehensive Attendance Report</div>
                <div style={{ fontSize: '0.8125rem', color: 'var(--gray-400)' }}>
                  Showing {filteredStudentStats.length} of {students.length} students · Minimum Threshold: {minAttendanceThreshold * 100}%
                </div>
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary btn-sm" onClick={() => setIsDefaulterNoticeOpen(true)}>
                   <AlertTriangle size={13} /> {features.isSchool ? 'Attendance Notice Board' : 'Defaulter Notice Board'}
                </button>
                {features.showExamDetention && (
                  <button className="btn btn-secondary btn-sm" onClick={() => setIsDetentionModalOpen(true)}>
                     <ShieldAlert size={13} /> Exam Detention List
                  </button>
                )}
                <button className="btn btn-secondary btn-sm" onClick={() => setIsDispatchModalOpen(true)}>
                   <Send size={13} /> {features.isSchool ? 'Notify Parents' : 'Dispatch Warnings'}
                </button>
                <button className="btn btn-secondary btn-sm" onClick={handleExportPDF}><Printer size={13} /> Export PDF</button>
                <button className="btn btn-primary btn-sm" onClick={handleExport}><Download size={13} /> Export CSV</button>
              </div>
            </div>

            {/* Defaulter Alert Banner */}
            {defaulters > 0 && (
              <div className="alert alert-danger" style={{ marginBottom: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <AlertTriangle size={15} style={{ flexShrink: 0 }} />
                  <div>
                    <strong>{defaulters} student(s) below {minAttendanceThreshold * 100}%: </strong>
                    {defaultersList.slice(0, 5).map((s) => `${s.student.name} (${s.pct}%)`).join(' · ')}
                    {defaultersList.length > 5 && ` and ${defaultersList.length - 5} more`}
                  </div>
                </div>
                <button
                  className="btn btn-danger btn-xs"
                  onClick={() => setIsDispatchModalOpen(true)}
                  style={{ whiteSpace: 'nowrap' }}
                >
                  <Send size={11} /> Dispatch Warnings ({defaulters})
                </button>
              </div>
            )}

            {/* Filter Bar */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.625rem',
                marginBottom: '1rem',
                flexWrap: 'wrap',
                background: 'var(--gray-50)',
                padding: '0.75rem 0.875rem',
                borderRadius: 'var(--r-md)',
                border: '1px solid var(--gray-200)',
              }}
            >
              {/* Search */}
              <div style={{ position: 'relative', flex: 1, minWidth: 170 }}>
                <Search size={14} style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)', color: 'var(--gray-400)' }} />
                <input
                  type="text"
                  placeholder="Search student or roll…"
                  value={reportSearch}
                  onChange={(e) => setReportSearch(e.target.value)}
                  className="form-input form-input-sm"
                  style={{ paddingLeft: '2rem' }}
                />
              </div>

              {/* Term filter */}
              <select
                className="form-select form-select-sm"
                style={{ width: 'auto' }}
                value={filterTerm}
                onChange={(e) => setFilterTerm(e.target.value)}
                aria-label="Filter by academic term"
              >
                <option value="ACTIVE">
                  {activeTerm ? `Active Term: ${activeTerm.name}` : academicTerms.length > 0 ? 'Active Term (None)' : 'Current Term (All)'}
                </option>
                <option value="ALL">All Terms (History)</option>
                {academicTerms.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.start_date} – {t.end_date}) {t.status === 'CLOSED' ? '[Closed]' : '[Active]'}
                  </option>
                ))}
              </select>

              {/* Department filter */}
              <select
                className="form-select form-select-sm"
                style={{ width: 'auto' }}
                value={filterDepartment}
                onChange={(e) => setFilterDepartment(e.target.value)}
              >
                <option value="ALL">All Departments</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>{d.name} ({d.code})</option>
                ))}
              </select>

              {/* Semester filter */}
              <select
                className="form-select form-select-sm"
                style={{ width: 'auto' }}
                value={filterSemester}
                onChange={(e) => setFilterSemester(e.target.value)}
              >
                <option value="ALL">All Semesters</option>
                <option value="3">Semester 3</option>
                <option value="5">Semester 5</option>
              </select>

              {/* Division filter */}
              <select
                className="form-select form-select-sm"
                style={{ width: 'auto' }}
                value={filterDivision}
                onChange={(e) => setFilterDivision(e.target.value)}
              >
                <option value="ALL">All Divisions</option>
                <option value="A">Division A</option>
                <option value="B">Division B</option>
              </select>

              {/* Subject filter */}
              <select
                className="form-select form-select-sm"
                style={{ width: 'auto' }}
                value={filterSubject}
                onChange={(e) => setFilterSubject(e.target.value)}
                aria-label="Filter by subject"
              >
                <option value="ALL">All Subjects</option>
                {subjects.map((sub) => (
                  <option key={sub.id} value={sub.id}>{sub.code} — {sub.name}</option>
                ))}
              </select>

              {/* Date range filters */}
              <input
                type="date"
                className="form-input form-input-sm"
                style={{ width: 'auto' }}
                value={filterFromDate}
                onChange={(e) => setFilterFromDate(e.target.value)}
                aria-label="From date"
                title="From date"
              />
              <input
                type="date"
                className="form-input form-input-sm"
                style={{ width: 'auto' }}
                value={filterToDate}
                onChange={(e) => setFilterToDate(e.target.value)}
                aria-label="To date"
                title="To date"
              />

              {/* Status filter */}
              <select
                className="form-select form-select-sm"
                style={{ width: 'auto' }}
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value as any)}
              >
                <option value="ALL">All Statuses</option>
                <option value="DEFAULTER">Below {Math.round(minAttendanceThreshold * 100)}%</option>
                <option value="ELIGIBLE">Eligible (≥{Math.round(minAttendanceThreshold * 100)}%)</option>
              </select>

              {(filterTerm !== 'ACTIVE' || filterDepartment !== 'ALL' || filterSemester !== 'ALL' || filterDivision !== 'ALL' || filterSubject !== 'ALL' || filterFromDate || filterToDate || filterStatus !== 'ALL' || reportSearch) && (
                <button
                  className="btn btn-ghost btn-xs"
                  onClick={() => {
                    setFilterTerm('ACTIVE');
                    setFilterDepartment('ALL');
                    setFilterSemester('ALL');
                    setFilterDivision('ALL');
                    setFilterSubject('ALL');
                    setFilterFromDate('');
                    setFilterToDate('');
                    setFilterStatus('ALL');
                    setReportSearch('');
                  }}
                  style={{ fontSize: '0.6875rem' }}
                >
                  Reset Filters
                </button>
              )}
            </div>

            {/* Attendance Trends Card */}
            {trendPoints.length > 0 && (
              <div className="card" style={{ marginBottom: '1rem', padding: '0.875rem 1rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap', gap: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: '0.875rem', color: 'var(--gray-900)' }}>
                    <TrendingUp size={15} color="var(--blue-600)" /> Attendance Trend (Last {trendPoints.length} Lecture Days)
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--gray-500)' }}>
                    Filtered avg: <strong style={{ color: 'var(--gray-900)' }}>{filteredSummary.pct}%</strong> ({filteredSummary.attended}/{filteredSummary.conducted} marks) · Below {Math.round(minAttendanceThreshold * 100)}%: <strong style={{ color: 'var(--red-600)' }}>{filteredStudentStats.filter((s) => s.isLow).length}</strong>
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'flex-end', gap: 6, height: 110, paddingTop: 12 }}>
                  {trendPoints.map((pt) => {
                    const low = pt.pct < minAttendanceThreshold * 100;
                    return (
                      <div
                        key={pt.date}
                        title={`${pt.date}: ${pt.pct}% (${pt.attended}/${pt.conducted})`}
                        style={{ flex: 1, minWidth: 18, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, height: '100%', justifyContent: 'flex-end' }}
                      >
                        <span style={{ fontSize: '0.625rem', fontWeight: 600, color: low ? 'var(--red-600)' : 'var(--gray-600)' }}>{Math.round(pt.pct)}%</span>
                        <div
                          style={{
                            width: '100%',
                            maxWidth: 28,
                            height: `${Math.max(8, Math.round(pt.pct * 0.72))}%`,
                            background: low ? 'var(--red-500, #ef4444)' : 'var(--blue-500, #3b82f6)',
                            borderRadius: '4px 4px 0 0',
                          }}
                        />
                        <span style={{ fontSize: '0.6rem', color: 'var(--gray-400)', whiteSpace: 'nowrap' }}>{pt.date.slice(5)}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Department-wise Analytics */}
            {departmentAnalytics.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
                {departmentAnalytics.map((d) => (
                  <div key={d.dept.id} className="card" style={{ padding: '0.75rem 0.875rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, fontSize: '0.8125rem', color: 'var(--gray-900)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                        <Building2 size={13} color="var(--blue-600)" /> {d.dept.name} ({d.dept.code})
                      </span>
                      <strong style={{ fontSize: '0.875rem', color: d.conducted > 0 && d.isLow ? 'var(--red-600)' : 'var(--green-600)' }}>
                        {d.conducted > 0 ? `${d.pct}%` : '—'}
                      </strong>
                    </div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                      {d.studentCount} students · {d.attended}/{d.conducted} marks · {d.defaulters} below threshold
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="table-scroll" style={{ maxHeight: 560 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Roll</th><th>Enrollment</th><th>Name</th>
                    <th>Dept</th><th>Sem</th><th>Div</th><th>Conducted</th>
                    <th>Present</th><th>Absent</th><th>Attendance %</th><th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredStudentStats.length === 0 ? (
                    <tr>
                      <td colSpan={11} style={{ textAlign: 'center', padding: '2rem', color: 'var(--gray-400)' }}>
                        No students matched the selected filters.
                      </td>
                    </tr>
                  ) : (
                    filteredStudentStats.map(({ student: s, total, present, absent, pct, isLow }) => {
                      const dept = departments.find((d) => d.id === s.department_id);
                      return (
                        <tr key={s.id}>
                          <td style={{ fontWeight: 700 }}>{s.roll_number}</td>
                          <td style={{ color: 'var(--gray-400)' }}>{s.enrollment_number}</td>
                          <td style={{ fontWeight: 600 }}>{s.name}</td>
                          <td style={{ fontSize: '0.75rem', color: 'var(--gray-500)' }}>{dept?.code || 'CE'}</td>
                          <td>{s.semester}</td><td>{s.division}</td><td>{total}</td>
                          <td style={{ color: 'var(--green-600)', fontWeight: 600 }}>{present}</td>
                          <td style={{ color: 'var(--red-600)' }}>{absent}</td>
                          <td>
                            {total === 0 ? (
                              <span style={{ color: 'var(--gray-400)' }}>—</span>
                            ) : (
                              <strong style={{ color: isLow ? 'var(--red-600)' : 'var(--green-600)' }}>{pct}%</strong>
                            )}
                          </td>
                          <td>
                            {total === 0 ? (
                              <span className="badge" style={{ background: 'var(--gray-100)', color: 'var(--gray-500)' }}>No attendance records</span>
                            ) : isLow ? (
                              <span className="badge badge-danger">Defaulter</span>
                            ) : (
                              <span className="badge badge-success">Eligible</span>
                            )}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {/* Missed Sessions Report */}
            <div style={{ marginTop: '1.5rem', padding: '1rem 1.25rem', border: '1px solid var(--gray-200)', borderRadius: 'var(--r-lg)', background: 'var(--gray-50)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.75rem' }}>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '0.9375rem', color: 'var(--gray-900)', display: 'flex', alignItems: 'center', gap: 6 }}>
                    <AlertTriangle size={15} color="var(--amber-600)" /> Missed-Session Report ({missedItems.length})
                  </div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--gray-500)' }}>
                    Scheduled lectures with no finalized attendance (holidays &amp; cancellations excluded). Unrecorded lectures never count as student absences.
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <select
                    className="form-select form-select-sm"
                    style={{ width: 'auto' }}
                    value={missedDays}
                    onChange={(e) => setMissedDays(Number(e.target.value))}
                    aria-label="Missed sessions window"
                  >
                    <option value={7}>Last 7 days</option>
                    <option value={14}>Last 14 days</option>
                    <option value={30}>Last 30 days</option>
                  </select>
                  <button type="button" className="btn btn-secondary btn-xs" onClick={() => void loadMissedSessions(missedDays)} disabled={missedLoading}>
                    <RefreshCw size={12} /> {missedLoading ? 'Checking…' : 'Refresh'}
                  </button>
                </div>
              </div>

              {missedItems.length === 0 ? (
                <div style={{ fontSize: '0.8125rem', color: 'var(--gray-500)', padding: '0.5rem 0' }}>
                  No unrecorded scheduled lectures found in the selected window.
                </div>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Date</th>
                        <th>Subject / Class</th>
                        <th>Assigned Instructor</th>
                        <th>Status</th>
                        <th style={{ textAlign: 'right' }}>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {missedItems.map((m) => {
                        const rowKey = `${m.class_id}:${m.date}`;
                        const busy = missedBusyKey === rowKey;
                        return (
                          <tr key={rowKey}>
                            <td style={{ fontWeight: 600 }}>{m.date}</td>
                            <td>
                              <div style={{ fontWeight: 600 }}>{m.subject_code} — {m.subject_name}</div>
                              <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                                Sem {m.semester} · Div {m.division} {m.schedule_time ? `· ${m.schedule_time}` : ''}
                              </div>
                            </td>
                            <td>
                              <span style={{ fontWeight: 600 }}>{m.faculty_name}</span>
                              {m.is_substitute && (
                                <span className="badge badge-info" style={{ marginLeft: 6 }}>Substitute</span>
                              )}
                            </td>
                            <td>
                              <span className={`badge ${m.status === 'UNCLOSED' ? 'badge-warning' : 'badge-danger'}`}>
                                {m.status === 'UNCLOSED' ? 'Unclosed Session' : 'No Session Recorded'}
                              </span>
                            </td>
                            <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                              <button
                                type="button"
                                className="btn btn-secondary btn-xs"
                                disabled={busy || !m.faculty_id}
                                onClick={async () => {
                                  setMissedBusyKey(rowKey);
                                  try {
                                    const res = await api<{ faculty_name: string; status: string }>('POST', '/api/admin/missed-sessions/follow-up', {
                                      class_id: m.class_id,
                                      date: m.date,
                                      faculty_id: m.faculty_id,
                                    });
                                    setAdminToastMsg(`Follow-up ${res.status === 'SENT' ? 'sent' : 'logged'} for ${res.faculty_name} (${m.date}).`);
                                  } finally {
                                    setMissedBusyKey(null);
                                  }
                                }}
                              >
                                <Send size={11} /> Follow Up
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost btn-xs"
                                disabled={busy}
                                style={{ marginLeft: 4 }}
                                onClick={async () => {
                                  const reason = window.prompt(`Reason for cancelling ${m.subject_code} on ${m.date}:`, 'Lecture cancelled');
                                  if (reason === null) return;
                                  setMissedBusyKey(rowKey);
                                  try {
                                    await api('POST', '/api/admin/missed-sessions/cancel', {
                                      class_id: m.class_id,
                                      date: m.date,
                                      reason,
                                    });
                                    setMissedItems((prev) => prev.filter((it) => !(it.class_id === m.class_id && it.date === m.date)));
                                    setAdminToastMsg(`Marked ${m.subject_code} (${m.date}) as cancelled.`);
                                  } finally {
                                    setMissedBusyKey(null);
                                  }
                                }}
                              >
                                Mark Cancelled
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}

        {/* ── STUDENTS ── */}
        {activeTab === 'STUDENTS' && (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)' }}>
                  Students Registry
                  <span style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--blue-600)', background: 'var(--blue-50)', padding: '0.15rem 0.5rem', borderRadius: 'var(--r-full)', marginLeft: 8 }}>
                    {students.length} enrolled
                  </span>
                </div>
                <div style={{ fontSize: '0.8125rem', color: 'var(--gray-400)', marginTop: 2 }}>
                  Active college enrollment database · Import spreadsheet to register new batches
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <div style={{ position: 'relative' }}>
                  <Search size={13} style={{ position: 'absolute', left: 9, top: '50%', transform: 'translateY(-50%)', color: 'var(--gray-400)' }} />
                  <input
                    type="text"
                    className="form-input form-input-sm"
                    placeholder="Search name or roll..."
                    value={studentSearch}
                    onChange={(e) => setStudentSearch(e.target.value)}
                    style={{ paddingLeft: '1.85rem', width: 190 }}
                  />
                </div>
                {can('students.manage') && (
                  <>
                    <button className="btn btn-primary btn-sm" onClick={() => setIsAddStudentOpen(true)}>
                      <Plus size={13} /> Add Student
                    </button>
                    <button className="btn btn-secondary btn-sm" onClick={() => setIsImportModalOpen(true)}>
                      <Upload size={13} /> Import CSV / Excel
                    </button>
                    <button className="btn btn-secondary btn-sm" onClick={() => setIsPromoteModalOpen(true)}>
                      <ArrowUpCircle size={13} /> Promote {terms.cohortUnit}
                    </button>
                  </>
                )}
              </div>
            </div>

            {/* Department-wise Analytics */}
            {departmentAnalytics.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
                {departmentAnalytics.map((d) => (
                  <div key={d.dept.id} className="card" style={{ padding: '0.75rem 0.875rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, fontSize: '0.8125rem', color: 'var(--gray-900)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                        <Building2 size={13} color="var(--blue-600)" /> {d.dept.name} ({d.dept.code})
                      </span>
                      <strong style={{ fontSize: '0.875rem', color: d.conducted > 0 && d.isLow ? 'var(--red-600)' : 'var(--green-600)' }}>
                        {d.conducted > 0 ? `${d.pct}%` : '—'}
                      </strong>
                    </div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                      {d.studentCount} students · {d.attended}/{d.conducted} marks · {d.defaulters} below threshold
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="table-scroll" style={{ maxHeight: 560 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Roll</th>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Enrollment ID</th>
                    <th>Department</th>
                    <th>Semester</th>
                    <th>Division</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {students
                    .filter((s) => {
                      if (!studentSearch.trim()) return true;
                      const q = studentSearch.toLowerCase();
                      return s.name.toLowerCase().includes(q) || s.roll_number.toLowerCase().includes(q) || s.enrollment_number.toLowerCase().includes(q);
                    })
                    .map((stu) => (
                      <tr key={stu.id}>
                        <td style={{ fontWeight: 700 }}>{stu.roll_number}</td>
                        <td style={{ fontWeight: 600 }}>
                          {stu.name}
                          <div>
                            {stu.face_registered ? <small style={{ color: 'var(--green-600)' }}>Face enrolled</small> :
                              <button className="btn btn-ghost btn-xs" onClick={() => setPortraitStudent(stu)}
                                style={{ color: 'var(--blue-600)', paddingLeft: 0 }}>Upload photo</button>}
                          </div>
                        </td>
                        <td style={{ color: 'var(--gray-500)', fontSize: '0.8125rem' }}>{stu.email}</td>
                        <td style={{ color: 'var(--gray-400)', fontSize: '0.8125rem' }}>{stu.enrollment_number}{can('students.manage') && <ProfileDetails kind="students" id={stu.id} name={stu.name} />}</td>
                        <td>{departments.find((d) => d.id === stu.department_id)?.name || 'Computer Engineering'}</td>
                        <td>Sem {stu.semester}</td>
                        <td>{stu.division}</td>
                        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                          <button
                            className="btn btn-ghost btn-xs"
                            title="Allot Classes & Subjects"
                            style={{ color: 'var(--blue-600)', marginRight: 6 }}
                            onClick={() => setEnrollingStudent(stu)}
                          >
                            <BookOpen size={13} style={{ marginRight: 3 }} /> Allot
                          </button>
                          <button
                            className="btn btn-ghost btn-xs"
                            title="Issue a new temporary password"
                            style={{ marginRight: 6 }}
                            onClick={async () => {
                              if (!window.confirm(`Reset ${stu.name}'s password? Their current password stops working.`)) return;
                              const pw = await resetStudentPassword(stu.id);
                              window.prompt(`Temporary password for ${stu.name} (login ID ${stu.enrollment_number}). Copy it now:`, pw);
                            }}
                          >
                            <KeyRound size={13} />
                          </button>
                          <button
                            className="btn btn-ghost btn-xs"
                            title="Remove Student"
                            style={{ color: 'var(--red-600)' }}
                            onClick={async () => {
                              if (window.confirm(`Remove ${stu.name} (Roll ${stu.roll_number})? This also deletes their attendance history and face profile.`)) {
                                await removeStudent(stu.id);
                                setAdminToastMsg(`Student ${stu.name} removed from registry.`);
                                setTimeout(() => setAdminToastMsg(null), 4000);
                              }
                            }}
                          >
                            <Trash2 size={12} />
                          </button>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ── FACULTY ── */}
        {activeTab === 'FACULTY' && (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)' }}>
                  Faculty Registry
                  <span style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--blue-600)', background: 'var(--blue-50)', padding: '0.15rem 0.5rem', borderRadius: 'var(--r-full)', marginLeft: 8 }}>
                    {facultyList.length} professors
                  </span>
                </div>
                <div style={{ fontSize: '0.8125rem', color: 'var(--gray-400)', marginTop: 2 }}>
                  Teaching staff across departments · Manage course loads and class allotments
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <div style={{ position: 'relative' }}>
                  <Search size={13} style={{ position: 'absolute', left: 9, top: '50%', transform: 'translateY(-50%)', color: 'var(--gray-400)' }} />
                  <input
                    type="text"
                    className="form-input form-input-sm"
                    placeholder="Search faculty or ID..."
                    value={facultySearch}
                    onChange={(e) => setFacultySearch(e.target.value)}
                    style={{ paddingLeft: '1.85rem', width: 200 }}
                  />
                </div>
                <button
                  className="btn btn-primary btn-sm"
                  onClick={() => setIsAddFacultyOpen(true)}
                >
                  <Plus size={13} /> Add Faculty
                </button>
                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() => setIsImportFacultyOpen(true)}
                >
                  <Upload size={13} /> Import CSV / Excel
                </button>
              </div>
            </div>

            {/* Department-wise Analytics */}
            {departmentAnalytics.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
                {departmentAnalytics.map((d) => (
                  <div key={d.dept.id} className="card" style={{ padding: '0.75rem 0.875rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, fontSize: '0.8125rem', color: 'var(--gray-900)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                        <Building2 size={13} color="var(--blue-600)" /> {d.dept.name} ({d.dept.code})
                      </span>
                      <strong style={{ fontSize: '0.875rem', color: d.conducted > 0 && d.isLow ? 'var(--red-600)' : 'var(--green-600)' }}>
                        {d.conducted > 0 ? `${d.pct}%` : '—'}
                      </strong>
                    </div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                      {d.studentCount} students · {d.attended}/{d.conducted} marks · {d.defaulters} below threshold
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="table-scroll" style={{ maxHeight: 560 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Employee ID</th>
                    <th>Name</th>
                    <th>Designation</th>
                    <th>Email</th>
                    <th>Department</th>
                    <th>Workload</th>
                    <th>Assigned Classes</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {facultyList
                    .filter((f) => {
                      if (!facultySearch.trim()) return true;
                      const q = facultySearch.toLowerCase();
                      return f.name.toLowerCase().includes(q) || f.employee_id.toLowerCase().includes(q) || f.email.toLowerCase().includes(q);
                    })
                    .map((fac) => {
                      const facultyClasses = classes.filter((c) => c.faculty_id === fac.id);
                      const assigned = facultyClasses
                        .map((c) => {
                          const s = subjects.find((sub) => sub.id === c.subject_id);
                          return `${s?.name || 'Class'} (Sem ${c.semester}-${c.division})`;
                        })
                        .filter(Boolean)
                        .join(', ');
                      const dept = departments.find((d) => d.id === fac.department_id);
                      const facSessions = sessions.filter((sess) => sess.faculty_id === fac.id && sess.status === 'CLOSED').length;
                      return (
                        <tr key={fac.id}>
                          <td style={{ fontWeight: 700 }}>{fac.employee_id}{can('faculty.manage') && <ProfileDetails kind="faculty" id={fac.id} name={fac.name} />}</td>
                          <td style={{ fontWeight: 600 }}>{fac.name}</td>
                          <td style={{ color: 'var(--gray-500)' }}>{fac.designation}</td>
                          <td style={{ color: 'var(--gray-400)' }}>{fac.email}</td>
                          <td>{dept?.name || 'Computer Engineering'}</td>
                          <td style={{ fontSize: '0.78rem', whiteSpace: 'nowrap', color: 'var(--gray-700)' }}>
                            <strong>{facultyClasses.length}</strong> classes · <strong>{facSessions}</strong> sessions
                          </td>
                          <td style={{ color: 'var(--blue-600)', fontWeight: 500 }}>
                            {assigned || <span style={{ color: 'var(--gray-400)', fontStyle: 'italic' }}>No classes assigned</span>}
                          </td>
                          <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                            <button
                              className="btn btn-ghost btn-xs"
                              title="Allot New Class to Faculty"
                              style={{ color: 'var(--blue-600)', marginRight: 6 }}
                              onClick={() => {
                                setEditingClass(null);
                                setPreselectedFacultyId(fac.id);
                                setIsTimetableModalOpen(true);
                              }}
                            >
                              <Calendar size={13} style={{ marginRight: 3 }} /> Allot Class
                            </button>
                            <button
                              className="btn btn-ghost btn-xs"
                              title="Remove Faculty Member"
                              style={{ color: 'var(--red-600)' }}
                              onClick={() => {
                                if (window.confirm(`Are you sure you want to remove ${fac.name} (${fac.employee_id})? Assigned classes will become unassigned.`)) {
                                  removeFaculty(fac.id);
                                  setAdminToastMsg(`Faculty member ${fac.name} removed.`);
                                  setTimeout(() => setAdminToastMsg(null), 4000);
                                }
                              }}
                            >
                              <Trash2 size={12} />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>

            <CohortAssignmentsCard />
            <FacultyLeaveTab />
          </div>
        )}

        {/* ── CLASSES & TIMETABLE ── */}
        {activeTab === 'CLASSES' && (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)' }}>
                  Classes &amp; Master Timetable
                  <span style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--blue-600)', background: 'var(--blue-50)', padding: '0.15rem 0.5rem', borderRadius: 'var(--r-full)', marginLeft: 8 }}>
                    {classes.length} scheduled slots
                  </span>
                </div>
                <div style={{ fontSize: '0.8125rem', color: 'var(--gray-400)', marginTop: 2 }}>
                  Master weekly schedule across semesters, divisions, classrooms and allotted faculty
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() => setIsManageSubjectsOpen(true)}
                  style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}
                >
                  <BookOpen size={13} /> Manage Subjects ({subjects.length})
                </button>
                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() => setIsImportTimetableOpen(true)}
                  style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}
                >
                  <Upload size={13} /> Import / Update Schedule
                </button>
                <button
                  className="btn btn-primary btn-sm"
                  onClick={() => {
                    setEditingClass(null);
                    setPreselectedFacultyId(undefined);
                    setIsTimetableModalOpen(true);
                  }}
                  style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}
                >
                  <Plus size={13} /> Schedule Class / Lecture
                </button>
              </div>
            </div>

            {/* Filter toolbar */}
            {timetableConflicts.length > 0 && (
              <div className="alert alert-warning" style={{ marginBottom: '1rem', flexDirection: 'column', alignItems: 'flex-start', gap: 4 }}>
                <div style={{ fontWeight: 700, fontSize: '0.84rem', display: 'flex', alignItems: 'center', gap: 6 }}>
                  <AlertTriangle size={15} /> {timetableConflicts.length} Timetable Conflict{timetableConflicts.length === 1 ? '' : 's'} Detected
                </div>
                <div style={{ fontSize: '0.78rem', display: 'flex', flexDirection: 'column', gap: 2 }}>
                  {timetableConflicts.slice(0, 6).map((cf, idx) => {
                    const clsA = classes.find((c) => c.id === cf.classAId);
                    const clsB = classes.find((c) => c.id === cf.classBId);
                    const subA = subjects.find((s) => s.id === clsA?.subject_id)?.code || 'Class A';
                    const subB = subjects.find((s) => s.id === clsB?.subject_id)?.code || 'Class B';
                    return (
                      <div key={idx}>
                        <strong>{cf.type.replace('_', ' ')}:</strong> {subA} ({clsA?.schedule_time}) vs {subB} ({clsB?.schedule_time}) — {cf.detail}
                      </div>
                    );
                  })}
                  {timetableConflicts.length > 6 && <div>…and {timetableConflicts.length - 6} more</div>}
                </div>
              </div>
            )}
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '1rem', flexWrap: 'wrap', padding: '0.75rem 1rem', background: 'var(--gray-50)', borderRadius: 'var(--r-md)', border: '1px solid var(--gray-200)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.8125rem', fontWeight: 600, color: 'var(--gray-700)' }}>
                <Filter size={13} /> Filter By:
              </div>

              <select
                className="form-input form-input-sm"
                value={classSemesterFilter}
                onChange={(e) => setClassSemesterFilter(e.target.value)}
                style={{ width: 'auto' }}
              >
                <option value="ALL">All Semesters</option>
                {[1, 2, 3, 4, 5, 6, 7, 8].map((s) => (
                  <option key={s} value={String(s)}>Semester {s}</option>
                ))}
              </select>

              <select
                className="form-input form-input-sm"
                value={classDivisionFilter}
                onChange={(e) => setClassDivisionFilter(e.target.value)}
                style={{ width: 'auto' }}
              >
                <option value="ALL">All Divisions</option>
                {['A', 'B', 'C', 'D'].map((d) => (
                  <option key={d} value={d}>Division {d}</option>
                ))}
              </select>

              <select
                className="form-input form-input-sm"
                value={classDayFilter}
                onChange={(e) => setClassDayFilter(e.target.value)}
                style={{ width: 'auto' }}
              >
                <option value="ALL">All Days</option>
                {['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'].map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>

              <div style={{ position: 'relative', marginLeft: 'auto' }}>
                <Search size={13} style={{ position: 'absolute', left: 9, top: '50%', transform: 'translateY(-50%)', color: 'var(--gray-400)' }} />
                <input
                  type="text"
                  className="form-input form-input-sm"
                  placeholder="Search subject or room..."
                  value={classSearch}
                  onChange={(e) => setClassSearch(e.target.value)}
                  style={{ paddingLeft: '1.85rem', width: 190 }}
                />
              </div>
            </div>

            {/* Department-wise Analytics */}
            {departmentAnalytics.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
                {departmentAnalytics.map((d) => (
                  <div key={d.dept.id} className="card" style={{ padding: '0.75rem 0.875rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, fontSize: '0.8125rem', color: 'var(--gray-900)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                        <Building2 size={13} color="var(--blue-600)" /> {d.dept.name} ({d.dept.code})
                      </span>
                      <strong style={{ fontSize: '0.875rem', color: d.conducted > 0 && d.isLow ? 'var(--red-600)' : 'var(--green-600)' }}>
                        {d.conducted > 0 ? `${d.pct}%` : '—'}
                      </strong>
                    </div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                      {d.studentCount} students · {d.attended}/{d.conducted} marks · {d.defaulters} below threshold
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="table-scroll" style={{ maxHeight: 560 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Subject</th>
                    <th>Cohort</th>
                    <th>Day</th>
                    <th>Schedule</th>
                    <th>Room</th>
                    <th>Allotted Faculty</th>
                    <th>Credits</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {classes
                    .filter((cls) => {
                      if (classSemesterFilter !== 'ALL' && String(cls.semester) !== classSemesterFilter) return false;
                      if (classDivisionFilter !== 'ALL' && cls.division !== classDivisionFilter) return false;
                      if (classDayFilter !== 'ALL' && cls.day_of_week !== classDayFilter) return false;
                      if (classSearch.trim()) {
                        const q = classSearch.toLowerCase();
                        const sub = subjects.find((s) => s.id === cls.subject_id);
                        const fac = facultyList.find((f) => f.id === cls.faculty_id);
                        return (
                          sub?.name.toLowerCase().includes(q) ||
                          sub?.code.toLowerCase().includes(q) ||
                          cls.room.toLowerCase().includes(q) ||
                          fac?.name.toLowerCase().includes(q)
                        );
                      }
                      return true;
                    })
                    .map((cls) => {
                      const sub = subjects.find((s) => s.id === cls.subject_id);
                      const fac = facultyList.find((f) => f.id === cls.faculty_id);
                      return (
                        <tr key={cls.id}>
                          <td style={{ fontWeight: 700 }}>{sub?.code || '—'}</td>
                          <td style={{ fontWeight: 600 }}>{sub?.name || 'Unknown'}</td>
                          <td><span className="badge badge-neutral">Sem {cls.semester} · Div {cls.division}</span></td>
                          <td style={{ color: 'var(--blue-600)', fontWeight: 600 }}>{cls.day_of_week || 'Monday'}</td>
                          <td style={{ color: 'var(--gray-600)', fontWeight: 500 }}>{cls.schedule_time}</td>
                          <td>{cls.room}</td>
                          <td>
                            {fac ? (
                              <span style={{ fontWeight: 500, color: 'var(--gray-800)' }}>{fac.name}</span>
                            ) : (
                              <span style={{ color: 'var(--amber-600)', fontStyle: 'italic', fontWeight: 500 }}>Unassigned</span>
                            )}
                          </td>
                          <td>{sub?.credits || 4} cr.</td>
                          <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                            <button
                              className="btn btn-ghost btn-xs"
                              title="Edit Timetable Entry"
                              style={{ color: 'var(--blue-600)', marginRight: 6 }}
                              onClick={() => {
                                setEditingClass(cls);
                                setPreselectedFacultyId(undefined);
                                setIsTimetableModalOpen(true);
                              }}
                            >
                              <Edit2 size={12} style={{ marginRight: 3 }} /> Edit
                            </button>
                            <button
                              className="btn btn-ghost btn-xs"
                              title="Delete Class Slot"
                              style={{ color: 'var(--red-600)' }}
                              onClick={() => {
                                if (window.confirm(`Remove ${sub?.name || 'this class'} (${cls.day_of_week} ${cls.schedule_time}) from timetable?`)) {
                                  removeClass(cls.id);
                                  setAdminToastMsg(`Class slot removed.`);
                                  setTimeout(() => setAdminToastMsg(null), 4000);
                                }
                              }}
                            >
                              <Trash2 size={12} />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ── SETTINGS ── */}
        {activeTab === 'ROLES' && <RolesPermissionsTab />}

        {activeTab === 'BATCHES' && features.showBatchesAndLabs && <BatchesTab />}

        {activeTab === 'SYLLABUS' && (
          <>
            <SyllabusTab />
            {features.isSchool && <SchoolDiaryPanel canPost />}
          </>
        )}

        {activeTab === 'EXAMS' && features.showComponentEligibility && (
          <>
            <ExamEligibilityTab />
            <ODApprovalPanel mode="ADMIN" />
          </>
        )}

        {activeTab === 'RESULTS' && <ResultsTab />}

        {activeTab === 'MONTHLY' && <MonthlyReportsTab />}

        {activeTab === 'DOCUMENTS' && <DocumentsTab />}

        {activeTab === 'SETUP' && <OnboardingWizardTab />}

        {activeTab === 'SETTINGS' && (
          <div>
            <AttendancePolicyCard />
            <div className="grid-2">
            {/* Rules */}
            <div style={{ padding: '1.25rem', border: '1px solid var(--gray-200)', borderRadius: 'var(--r-lg)', background: 'var(--gray-50)' }}>
              <div style={{ fontWeight: 700, fontSize: '0.9375rem', color: 'var(--gray-900)', marginBottom: '1rem' }}>Academic Attendance Rules</div>

              <div className="form-group">
                <label className="form-label">
                  Minimum Attendance Requirement —{' '}
                  <strong style={{ color: 'var(--blue-600)' }}>{minAttendanceThreshold * 100}%</strong>
                </label>
                <input
                  type="range" min="60" max="90" step="5"
                  value={minAttendanceThreshold * 100}
                  onChange={(e) => setMinAttendanceThreshold(parseInt(e.target.value) / 100)}
                  style={{ width: '100%', accentColor: 'var(--blue-600)', height: 20 }}
                />
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.6875rem', color: 'var(--gray-400)' }}>
                  <span>60%</span><span>75% (Standard)</span><span>90% (Strict)</span>
                </div>
              </div>

              <div className="form-group">
                <label className="form-label">QR Token Lifetime</label>
                <select className="form-select" defaultValue="30">
                  <option value="20">20 Seconds — High Security</option>
                  <option value="30">30 Seconds — Recommended</option>
                  <option value="60">60 Seconds</option>
                </select>
              </div>

              <div className="alert alert-info" style={{ fontSize: '0.8125rem', marginBottom: '0.875rem' }}>
                Changes apply immediately. Students below threshold will be flagged as defaulters.
              </div>

              <button
                type="button"
                className="btn btn-secondary"
                style={{ width: '100%', justifyContent: 'center' }}
                onClick={async () => {
                  const snapshot = await api<Record<string, unknown>>('GET', '/api/admin/backup');
                  const blob = new Blob([JSON.stringify(snapshot, null, 2)], { type: 'application/json' });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url;
                  a.download = `attendpulse-data-export-${new Date().toISOString().slice(0, 10)}.json`;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
              >
                <Download size={14} /> Export Academic Data (JSON)
              </button>
            </div>

            {/* Announcements */}
            <div style={{ padding: '1.25rem', border: '1px solid var(--gray-200)', borderRadius: 'var(--r-lg)', background: 'var(--gray-50)' }}>
              <div style={{ fontWeight: 700, fontSize: '0.9375rem', color: 'var(--gray-900)', marginBottom: '1rem' }}>Broadcast Notice</div>
              <form onSubmit={handlePostAnnouncement}>
                <div className="form-group">
                  <label className="form-label">Notice Title</label>
                  <input type="text" className="form-input" placeholder="e.g. Low Attendance Warning" value={announcementTitle} onChange={(e) => setAnnouncementTitle(e.target.value)} required />
                </div>
                <div className="form-group">
                  <label className="form-label">Category</label>
                  <select className="form-select" value={announcementCategory} onChange={(e) => setAnnouncementCategory(e.target.value as any)}>
                    <option value="ATTENDANCE">Attendance Warning</option>
                    <option value="ACADEMIC">Academic / Exam</option>
                    <option value="GENERAL">General Notice</option>
                    <option value="ALERT">Urgent Alert</option>
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label">Content</label>
                  <textarea className="form-textarea" rows={4} placeholder="Message displayed to all students & faculty…" value={announcementContent} onChange={(e) => setAnnouncementContent(e.target.value)} required />
                </div>
                <button type="submit" className="btn btn-primary" style={{ width: '100%' }}>
                  <Megaphone size={14} /> Publish Announcement
                </button>
              </form>
            </div>
            </div>
          </div>
        )}

        {/* ── ACADEMIC TERMS ── */}
        {activeTab === 'TERMS' && (
          <div style={{ padding: '1.25rem', border: '1px solid var(--gray-200)', borderRadius: 'var(--r-lg)', background: 'var(--gray-50)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '1rem' }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '0.9375rem', color: 'var(--gray-900)' }}>Academic Term Management</div>
                <div style={{ fontSize: '0.78rem', color: 'var(--gray-500)' }}>
                  Active term dates control attendance percentages, eligibility, and warning alerts. Closed terms remain available in Reports.
                </div>
              </div>
              {activeTerm && (
                <span className="badge badge-success">
                  Active: {activeTerm.name} ({activeTerm.start_date} – {activeTerm.end_date})
                </span>
              )}
            </div>

            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (!termName.trim() || !termStart || !termEnd || termBusy) return;
                setTermBusy(true);
                try {
                  await createTerm({ name: termName.trim(), start_date: termStart, end_date: termEnd, activate: termActivate });
                  setTermName('');
                  setTermStart('');
                  setTermEnd('');
                  setAdminToastMsg('Academic term created.');
                } catch {
                  // handled by api client
                } finally {
                  setTermBusy(false);
                }
              }}
              style={{ display: 'flex', gap: '0.625rem', flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: '1rem' }}
            >
              <div style={{ flex: '1 1 180px' }}>
                <label className="form-label" style={{ fontSize: '0.75rem' }}>Term Name</label>
                <input
                  type="text"
                  className="form-input form-input-sm"
                  placeholder="e.g. Spring 2027"
                  value={termName}
                  onChange={(e) => setTermName(e.target.value)}
                  required
                />
              </div>
              <div>
                <label className="form-label" style={{ fontSize: '0.75rem' }}>Start Date</label>
                <input type="date" className="form-input form-input-sm" value={termStart} onChange={(e) => setTermStart(e.target.value)} required />
              </div>
              <div>
                <label className="form-label" style={{ fontSize: '0.75rem' }}>End Date</label>
                <input type="date" className="form-input form-input-sm" value={termEnd} onChange={(e) => setTermEnd(e.target.value)} required />
              </div>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: '0.8rem', paddingBottom: 6, cursor: 'pointer' }}>
                <input type="checkbox" checked={termActivate} onChange={(e) => setTermActivate(e.target.checked)} />
                Set active immediately
              </label>
              <button type="submit" className="btn btn-primary btn-sm" disabled={termBusy}>
                <Plus size={13} /> Add Term
              </button>
            </form>

            {academicTerms.length === 0 ? (
              <div style={{ fontSize: '0.8125rem', color: 'var(--gray-500)', padding: '0.5rem 0' }}>
                No academic terms configured yet. All attendance records are currently included in active calculations.
              </div>
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Term</th>
                      <th>Dates</th>
                      <th>Status</th>
                      <th style={{ textAlign: 'right' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {academicTerms.map((term) => {
                      const isEditing = editingTermId === term.id;
                      return (
                        <tr key={term.id}>
                          <td style={{ fontWeight: 600 }}>
                            {isEditing ? (
                              <input type="text" className="form-input form-input-sm" value={editTermName} onChange={(e) => setEditTermName(e.target.value)} />
                            ) : term.name}
                          </td>
                          <td>
                            {isEditing ? (
                              <div style={{ display: 'flex', gap: 4 }}>
                                <input type="date" className="form-input form-input-sm" value={editTermStart} onChange={(e) => setEditTermStart(e.target.value)} />
                                <input type="date" className="form-input form-input-sm" value={editTermEnd} onChange={(e) => setEditTermEnd(e.target.value)} />
                              </div>
                            ) : (
                              `${term.start_date} – ${term.end_date}`
                            )}
                          </td>
                          <td>
                            <span className={`badge ${term.status === 'ACTIVE' ? 'badge-success' : 'badge-info'}`}>
                              {term.status === 'ACTIVE' ? 'Active' : 'Closed'}
                            </span>
                          </td>
                          <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                            {isEditing ? (
                              <>
                                <button
                                  type="button"
                                  className="btn btn-primary btn-xs"
                                  disabled={termBusy}
                                  onClick={async () => {
                                    setTermBusy(true);
                                    try {
                                      await updateTerm(term.id, { name: editTermName, start_date: editTermStart, end_date: editTermEnd });
                                      setEditingTermId(null);
                                      setAdminToastMsg('Term updated.');
                                    } finally {
                                      setTermBusy(false);
                                    }
                                  }}
                                >
                                  Save
                                </button>
                                <button type="button" className="btn btn-ghost btn-xs" onClick={() => setEditingTermId(null)} style={{ marginLeft: 4 }}>
                                  Cancel
                                </button>
                              </>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-xs"
                                  onClick={() => {
                                    setEditingTermId(term.id);
                                    setEditTermName(term.name);
                                    setEditTermStart(term.start_date);
                                    setEditTermEnd(term.end_date);
                                  }}
                                >
                                  Edit Dates
                                </button>
                                {term.status === 'ACTIVE' ? (
                                  <button
                                    type="button"
                                    className="btn btn-secondary btn-xs"
                                    disabled={termBusy}
                                    style={{ marginLeft: 4 }}
                                    onClick={async () => {
                                      if (!window.confirm(`Close "${term.name}"? It will remain available in Reports.`)) return;
                                      setTermBusy(true);
                                      try {
                                        await closeTerm(term.id);
                                        setAdminToastMsg(`Term "${term.name}" closed.`);
                                      } finally {
                                        setTermBusy(false);
                                      }
                                    }}
                                  >
                                    Close Term
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    className="btn btn-primary btn-xs"
                                    disabled={termBusy}
                                    style={{ marginLeft: 4 }}
                                    onClick={async () => {
                                      setTermBusy(true);
                                      try {
                                        await activateTerm(term.id);
                                        setAdminToastMsg(`Term "${term.name}" is now active.`);
                                      } finally {
                                        setTermBusy(false);
                                      }
                                    }}
                                  >
                                    Set Active
                                  </button>
                                )}
                              </>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* ── AUDIT LOGS ── */}
        {activeTab === 'AUDIT' && (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.75rem' }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--gray-900)' }}>Attendance Audit Logs</div>
                <div style={{ fontSize: '0.8125rem', color: 'var(--gray-400)', marginTop: 2 }}>
                  Tracks manual marks, roll calls, correction approvals/rejections, and session closures
                </div>
              </div>
              <button className="btn btn-secondary btn-sm" onClick={() => void loadAuditLogs()} disabled={auditLoading}>
                <RefreshCw size={13} /> {auditLoading ? 'Refreshing…' : 'Refresh'}
              </button>
            </div>

            {/* Department-wise Analytics */}
            {departmentAnalytics.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
                {departmentAnalytics.map((d) => (
                  <div key={d.dept.id} className="card" style={{ padding: '0.75rem 0.875rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, fontSize: '0.8125rem', color: 'var(--gray-900)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                        <Building2 size={13} color="var(--blue-600)" /> {d.dept.name} ({d.dept.code})
                      </span>
                      <strong style={{ fontSize: '0.875rem', color: d.conducted > 0 && d.isLow ? 'var(--red-600)' : 'var(--green-600)' }}>
                        {d.conducted > 0 ? `${d.pct}%` : '—'}
                      </strong>
                    </div>
                    <div style={{ fontSize: '0.72rem', color: 'var(--gray-500)' }}>
                      {d.studentCount} students · {d.attended}/{d.conducted} marks · {d.defaulters} below threshold
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Actor</th>
                    <th>Action</th>
                    <th>Student</th>
                    <th>Change</th>
                    <th>Reason / Details</th>
                  </tr>
                </thead>
                <tbody>
                  {auditLogs.length === 0 ? (
                    <tr>
                      <td colSpan={6} style={{ textAlign: 'center', padding: '1.5rem', color: 'var(--gray-400)' }}>
                        {auditLoading ? 'Loading audit logs…' : 'No audit log entries recorded yet.'}
                      </td>
                    </tr>
                  ) : (
                    auditLogs.map((log) => {
                      const stu = log.student_id ? students.find((s) => s.id === log.student_id) : null;
                      return (
                      <tr key={log.id}>
                        <td style={{ fontSize: '0.78rem', whiteSpace: 'nowrap' }}>{log.created_at.replace('T', ' ')}</td>
                        <td style={{ fontSize: '0.8125rem' }}>
                          <strong>{log.actor_name}</strong>{' '}
                          <span style={{ fontSize: '0.7rem', color: 'var(--gray-500)' }}>({log.actor_role})</span>
                        </td>
                        <td><span className="badge badge-info">{log.action}</span></td>
                        <td style={{ fontSize: '0.78rem' }}>{stu ? `${stu.name} (${stu.roll_number})` : (log.student_id || '—')}</td>
                        <td style={{ fontSize: '0.78rem' }}>
                          {log.old_status || log.new_status
                            ? `${log.old_status ?? '—'} → ${log.new_status ?? '—'}`
                            : '—'}
                        </td>
                        <td style={{ fontSize: '0.78rem', color: 'var(--gray-600)' }}>{log.reason || '—'}</td>
                      </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* Modal: Manually Add Student */}
      {portraitStudent && <PortraitModal student={portraitStudent} onClose={() => setPortraitStudent(null)} />}
      <AddStudentModal
        key={String(isAddStudentOpen)}
        isOpen={isAddStudentOpen}
        onClose={() => setIsAddStudentOpen(false)}
        onSuccess={(name) => {
          setAddStudentSuccessMsg(`Student "${name}" was successfully registered and enrolled into active classes.`);
          setTimeout(() => setAddStudentSuccessMsg(null), 6000);
        }}
      />

      {/* Modal: Import Students from CSV / Excel */}
      <ImportStudentsModal
        isOpen={isImportModalOpen}
        onClose={() => setIsImportModalOpen(false)}
      />

      {/* Modal: Import Faculty from CSV / Excel */}
      <ImportFacultyModal
        isOpen={isImportFacultyOpen}
        onClose={() => setIsImportFacultyOpen(false)}
        onSuccess={(msg) => {
          setAdminToastMsg(msg);
          setTimeout(() => setAdminToastMsg(null), 5000);
        }}
      />

      {/* Modal: Bulk Student Semester Promotion */}
      <PromoteStudentsModal
        isOpen={isPromoteModalOpen}
        onClose={() => setIsPromoteModalOpen(false)}
        onSuccess={(msg) => {
          setAdminToastMsg(msg);
          setTimeout(() => setAdminToastMsg(null), 5000);
        }}
      />

      {/* Modal: Campus Defaulter Notice Board */}
      <DefaulterNoticeModal
        isOpen={isDefaulterNoticeOpen}
        onClose={() => setIsDefaulterNoticeOpen(false)}
      />

      {/* Modal: Official Exam Detention List (College only) */}
      {features.showExamDetention && (
        <DetentionListModal
          isOpen={isDetentionModalOpen}
          onClose={() => setIsDetentionModalOpen(false)}
        />
      )}

      {/* Modal: Academic Calendar & Holidays (Admin Manageable) */}
      <AcademicCalendarModal
        isOpen={isCalendarOpen}
        onClose={() => setIsCalendarOpen(false)}
      />

      {/* Modal: Dispatch Defaulter Warnings */}
      <DispatchWarningModal
        isOpen={isDispatchModalOpen}
        onClose={() => setIsDispatchModalOpen(false)}
        defaulters={defaultersList}
        thresholdPct={Math.round(minAttendanceThreshold * 100)}
        onDispatchSuccess={(sent, queued) => {
          setDispatchSuccessMsg(
            sent > 0 ? `Attendance warnings emailed to ${sent} students.` : `${queued} attendance warnings saved to the outbox (email not configured).`
          );
        }}
      />

      {/* Modal: Add Faculty Member */}
      <AddFacultyModal
        isOpen={isAddFacultyOpen}
        onClose={() => setIsAddFacultyOpen(false)}
        onSuccess={(name) => {
          setAdminToastMsg(`Faculty member "${name}" registered successfully.`);
          setTimeout(() => setAdminToastMsg(null), 5000);
        }}
      />

      {/* Modal: Schedule or Edit Class Timetable Entry */}
      <AdminClassTimetableModal
        isOpen={isTimetableModalOpen}
        onClose={() => {
          setIsTimetableModalOpen(false);
          setEditingClass(null);
          setPreselectedFacultyId(undefined);
        }}
        initialClass={editingClass}
        preselectedFacultyId={preselectedFacultyId}
        onSuccess={(msg) => {
          setAdminToastMsg(msg);
          setTimeout(() => setAdminToastMsg(null), 5000);
        }}
      />

      {/* Modal: Manage Curriculum Subjects */}
      <ManageSubjectsModal
        isOpen={isManageSubjectsOpen}
        onClose={() => setIsManageSubjectsOpen(false)}
        onSuccess={(msg) => {
          setAdminToastMsg(msg);
          setTimeout(() => setAdminToastMsg(null), 5000);
        }}
      />

      {/* Modal: Import or Update Scheduled Classes from CSV / Excel */}
      <ImportTimetableModal
        isOpen={isImportTimetableOpen}
        onClose={() => setIsImportTimetableOpen(false)}
      />

      {/* Modal: Manage Individual Student Class Allotments */}
      <ManageStudentEnrollmentsModal
        isOpen={enrollingStudent !== null}
        onClose={() => setEnrollingStudent(null)}
        student={enrollingStudent}
        onSuccess={(msg) => {
          setAdminToastMsg(msg);
          setTimeout(() => setAdminToastMsg(null), 5000);
        }}
      />
    </div>
  );
};
