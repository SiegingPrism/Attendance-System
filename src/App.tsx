import React, { useEffect } from 'react';
import { AttendanceProvider, useAttendance } from './context/AttendanceContext';
import { AppRoute, useAppRouter } from './utils/router';
import { LoginPage } from './pages/LoginPage';
import { ChangePasswordModal } from './components/common/ChangePasswordModal';

const StudentPage = React.lazy(() => import('./pages/StudentPage').then(m => ({ default: m.StudentPage })));
const FacultyPage = React.lazy(() => import('./pages/FacultyPage').then(m => ({ default: m.FacultyPage })));
const AdminPage = React.lazy(() => import('./pages/AdminPage').then(m => ({ default: m.AdminPage })));
const SuperAdminPage = React.lazy(() => import('./pages/SuperAdminPage').then(m => ({ default: m.SuperAdminPage })));
const ParentPortalPage = React.lazy(() => import('./pages/ParentPortalPage').then(m => ({ default: m.ParentPortalPage })));

const AppContent: React.FC = () => {
  const { currentRoute, navigateTo } = useAppRouter();
  const { authStatus, currentRole, currentUser } = useAttendance();

  // Each account only ever sees its own portal: a student typing #/admin lands on #/student.
  useEffect(() => {
    if (authStatus === 'authenticated' && currentRoute !== currentRole) {
      navigateTo(currentRole as AppRoute);
    }
    if (authStatus === 'anonymous' && currentRoute !== 'LOGIN' && currentRoute !== 'PARENT') {
      navigateTo('LOGIN');
    }
  }, [authStatus, currentRole, currentRoute, navigateTo]);

  if (currentRoute === 'PARENT') {
    return (
      <React.Suspense fallback={<div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center' }}>Loading…</div>}>
        <ParentPortalPage onBack={() => navigateTo('LOGIN')} />
      </React.Suspense>
    );
  }

  if (authStatus === 'loading') {
    return (
      <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', color: 'var(--text-muted)' }}>
        Loading…
      </div>
    );
  }

  if (authStatus !== 'authenticated') {
    return <LoginPage onNavigate={navigateTo} />;
  }

  if (currentUser.must_change_password) {
    return <ChangePasswordModal required onClose={() => undefined} />;
  }

  return (
    <>
      {currentRole === 'STUDENT' && <StudentPage onNavigate={navigateTo} />}
      {currentRole === 'FACULTY' && <FacultyPage onNavigate={navigateTo} />}
      {currentRole === 'ADMIN' && <AdminPage onNavigate={navigateTo} />}
      {currentRole === 'SUPER_ADMIN' && <SuperAdminPage onNavigate={navigateTo} />}
    </>
  );
};

export default function App() {
  return (
    <AttendanceProvider>
      <React.Suspense fallback={<p role="status" style={{ textAlign: 'center', padding: '3rem' }}>Loading your portal…</p>}>
        <AppContent />
      </React.Suspense>
    </AttendanceProvider>
  );
}
