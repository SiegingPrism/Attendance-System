import React from 'react';
import { Navbar } from '../components/layout/Navbar';
import { SuperAdminDashboard } from '../components/superadmin/SuperAdminDashboard';
import type { AppRoute } from '../utils/router';

interface SuperAdminPageProps {
  onNavigate: (route: AppRoute) => void;
}

export const SuperAdminPage: React.FC<SuperAdminPageProps> = ({ onNavigate }) => {
  return (
    <div className="app-container">
      <Navbar currentRoute="SUPER_ADMIN" onNavigate={onNavigate} />
      <main className="main-content">
        <SuperAdminDashboard />
      </main>
    </div>
  );
};
