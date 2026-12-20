import React, { useState, useEffect } from 'react';
import {
  QrCode, GraduationCap, UserCheck, ShieldCheck, Lock, Mail,
  ArrowRight, CheckCircle2, AlertCircle, Eye, EyeOff,
  Server, KeyRound, User, Building2, Sparkles,
} from 'lucide-react';
import { useAttendance } from '../context/AttendanceContext';
import { checkHealth } from '../api/client';
import { AppRoute } from '../utils/router';
import { InstitutionType, UserRole } from '../types';

// Demo account shortcuts are only available in development.
const SHOW_DEMO_LOGINS = import.meta.env.DEV && import.meta.env.VITE_HIDE_DEMO_LOGINS !== 'true';

interface LoginPageProps {
  onNavigate: (route: AppRoute) => void;
}

interface PublicBranding {
  name: string;
  code: string;
  institution_type: InstitutionType;
  primary_color: string;
  logo_url: string;
}

function getInitialCodeFromUrl(): string {
  try {
    const hash = window.location.hash || '';
    const qIdx = hash.indexOf('?');
    if (qIdx >= 0) {
      const params = new URLSearchParams(hash.slice(qIdx + 1));
      const c = params.get('code');
      if (c) return c.toUpperCase();
    }
    const search = new URLSearchParams(window.location.search);
    const c = search.get('code');
    return c ? c.toUpperCase() : '';
  } catch {
    return '';
  }
}

export const LoginPage: React.FC<LoginPageProps> = ({ onNavigate }) => {
  const { login } = useAttendance();
  const [selectedRole, setSelectedRole] = useState<UserRole>('STUDENT');
  const [institutionCode, setInstitutionCode] = useState<string>(getInitialCodeFromUrl);
  const [branding, setBranding] = useState<PublicBranding | null>(null);
  const [brandingState, setBrandingState] = useState<'IDLE' | 'LOADING' | 'FOUND' | 'NOT_FOUND'>('IDLE');

  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [totpCode, setTotpCode] = useState('');
  const [showTotpField, setShowTotpField] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);

  useEffect(() => {
    checkHealth().then(setApiOnline);
  }, []);

  // Debounced public branding lookup when the user enters an institution code
  useEffect(() => {
    const code = institutionCode.trim();
    if (code.length < 2) {
      setBranding(null);
      setBrandingState('IDLE');
      return;
    }
    let cancelled = false;
    setBrandingState('LOADING');
    const timer = window.setTimeout(async () => {
      try {
        const res = await fetch(`/api/auth/institution-branding?code=${encodeURIComponent(code)}`);
        if (cancelled) return;
        if (res.ok) {
          const data: PublicBranding = await res.json();
          setBranding(data);
          setBrandingState('FOUND');
        } else {
          setBranding(null);
          setBrandingState('NOT_FOUND');
        }
      } catch {
        if (!cancelled) {
          setBranding(null);
          setBrandingState('IDLE');
        }
      }
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [institutionCode]);

  const accent = branding?.primary_color || '#2563eb';
  const isSchool = branding?.institution_type === 'SCHOOL';

  const handleRoleTabChange = (role: UserRole) => {
    setSelectedRole(role);
    setErrorMsg('');
    setIdentifier('');
    setPassword('');
  };

  const signIn = async (role: UserRole, id: string, pw: string) => {
    setErrorMsg('');
    setIsLoading(true);
    try {
      const signedInRole = await login(
        id.trim(),
        pw,
        role,
        institutionCode.trim() || undefined,
        totpCode.trim() || undefined,
      );
      onNavigate(signedInRole);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Sign-in failed.';
      if (msg.toLowerCase().includes('two-factor')) {
        setShowTotpField(true);
      }
      setErrorMsg(msg);
    } finally {
      setIsLoading(false);
    }
  };

  const handleLoginSubmit = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    void signIn(selectedRole, identifier, password);
  };

  const handleQuickDemoLogin = (role: UserRole, id: string, pw: string) => {
    setIdentifier(id);
    setPassword(pw);
    void signIn(role, id, pw);
  };

  const roleConfig: Array<{ role: UserRole; label: string; Icon: React.FC<{ size?: number }> }> = [
    { role: 'STUDENT', label: 'Student', Icon: GraduationCap },
    { role: 'FACULTY', label: isSchool ? 'Teacher' : 'Faculty', Icon: UserCheck },
    { role: 'ADMIN', label: 'Admin', Icon: ShieldCheck },
  ];

  const identifierLabel =
    selectedRole === 'STUDENT'
      ? isSchool ? 'Admission Number or Email' : 'Enrollment Number or Student Email'
      : selectedRole === 'FACULTY'
        ? isSchool ? 'Teacher ID or Email' : 'Employee ID or Faculty Email'
        : 'Administrator Email';

  const identifierPlaceholder =
    selectedRole === 'STUDENT'
      ? isSchool ? 'e.g. SCH202601 or student@school.edu' : 'e.g. EN202401 or aarav.p@student.college.edu'
      : selectedRole === 'FACULTY'
        ? 'e.g. EMP101 or teacher@school.edu'
        : 'e.g. admin@institution.edu';

  const highlights = isSchool
    ? [
        'Daily homeroom roll-call with half-day & late tracking',
        'Dedicated Parent Portal with instant leave updates',
        'Term progress reports, syllabus & document vault',
      ]
    : [
        'Server-signed rotating QR & face recognition check-in',
        'Lab/tutorial batch splits & component eligibility rules',
        'Exam hall tickets, detention lists & audit trails',
      ];

  return (
    <div
      style={{
        minHeight: '100vh',
        background: '#f8fafc',
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))',
        fontFamily: 'var(--font-sans)',
      }}
    >
      {/* ── Left Institutional Branding Panel ── */}
      <aside
        style={{
          position: 'relative',
          overflow: 'hidden',
          background: `linear-gradient(155deg, #0f172a 0%, #172554 55%, #0f172a 100%)`,
          color: '#f8fafc',
          padding: '2.75rem clamp(1.5rem, 4vw, 3.75rem)',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between',
          gap: '2.5rem',
        }}
      >
        {/* Dynamic brand tint orbs */}
        <div
          style={{
            position: 'absolute',
            top: '-18%',
            right: '-12%',
            width: 420,
            height: 420,
            borderRadius: '50%',
            background: `radial-gradient(circle, ${accent}55 0%, transparent 70%)`,
            pointerEvents: 'none',
          }}
        />
        <div
          style={{
            position: 'absolute',
            bottom: '-20%',
            left: '-15%',
            width: 360,
            height: 360,
            borderRadius: '50%',
            background: 'radial-gradient(circle, rgba(16,185,129,0.22) 0%, transparent 70%)',
            pointerEvents: 'none',
          }}
        />

        {/* Top bar: Platform badge + status */}
        <div style={{ position: 'relative', zIndex: 1, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.75rem', flexWrap: 'wrap' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.5rem', fontWeight: 700, fontSize: '0.9rem', letterSpacing: '-0.01em' }}>
            <span
              style={{
                width: 28,
                height: 28,
                borderRadius: 8,
                background: accent,
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                boxShadow: `0 4px 12px ${accent}66`,
              }}
            >
              <QrCode size={15} color="#fff" />
            </span>
            <span>AttendPulse</span>
          </div>

          <div
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.375rem',
              padding: '0.25rem 0.65rem',
              borderRadius: '9999px',
              background: apiOnline === false ? 'rgba(239,68,68,0.16)' : 'rgba(16,185,129,0.16)',
              border: `1px solid ${apiOnline === false ? 'rgba(248,113,113,0.4)' : 'rgba(52,211,153,0.4)'}`,
              fontSize: '0.7rem',
              fontWeight: 600,
              color: apiOnline === false ? '#fecaca' : '#a7f3d0',
            }}
          >
            <span
              style={{
                width: 6,
                height: 6,
                borderRadius: '50%',
                background: apiOnline === false ? '#ef4444' : '#34d399',
              }}
            />
            <Server size={11} />
            {apiOnline === null ? 'Connecting…' : apiOnline ? 'Service online' : 'Service offline'}
          </div>
        </div>

        {/* Centerpiece: Institution Logo Slot + Name + Highlights */}
        <div style={{ position: 'relative', zIndex: 1, maxWidth: 480 }}>
          {/* Dedicated Institution Logo Slot */}
          <div style={{ marginBottom: '1.5rem', display: 'flex', alignItems: 'center', gap: '1rem' }}>
            <div
              style={{
                width: 82,
                height: 82,
                borderRadius: 18,
                background: branding?.logo_url ? '#ffffff' : 'rgba(255,255,255,0.08)',
                border: branding?.logo_url ? '2px solid rgba(255,255,255,0.9)' : '1.5px dashed rgba(255,255,255,0.32)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                overflow: 'hidden',
                flexShrink: 0,
                boxShadow: branding?.logo_url ? '0 12px 30px rgba(0,0,0,0.3)' : 'none',
              }}
            >
              {branding?.logo_url ? (
                <img
                  src={branding.logo_url}
                  alt={`${branding.name} logo`}
                  style={{ width: '100%', height: '100%', objectFit: 'contain', padding: 6 }}
                />
              ) : (
                <div style={{ textAlign: 'center', padding: 6, color: 'rgba(226,232,240,0.85)' }}>
                  <Building2 size={26} />
                  <div style={{ fontSize: '0.58rem', fontWeight: 600, letterSpacing: '0.04em', textTransform: 'uppercase', marginTop: 3 }}>
                    Logo
                  </div>
                </div>
              )}
            </div>

            <div>
              {branding ? (
                <>
                  <div
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.35rem',
                      padding: '0.18rem 0.6rem',
                      borderRadius: '9999px',
                      background: `${accent}33`,
                      border: `1px solid ${accent}99`,
                      fontSize: '0.68rem',
                      fontWeight: 700,
                      letterSpacing: '0.04em',
                      textTransform: 'uppercase',
                      color: '#e0e7ff',
                      marginBottom: '0.35rem',
                    }}
                  >
                    <Sparkles size={10} /> {isSchool ? 'School Portal' : 'College Portal'}
                  </div>
                  <div style={{ fontSize: '1.15rem', fontWeight: 800, lineHeight: 1.2 }}>{branding.name}</div>
                  <div style={{ fontSize: '0.78rem', color: 'rgba(203,213,225,0.85)', marginTop: 2 }}>
                    Code: {branding.code}
                  </div>
                </>
              ) : (
                <div style={{ fontSize: '0.78rem', color: 'rgba(203,213,225,0.85)', lineHeight: 1.45 }}>
                  <strong style={{ color: '#fff', display: 'block', fontSize: '0.85rem', marginBottom: 2 }}>
                    Your Institution Crest
                  </strong>
                  Enter your institution code to load your logo, or upload one in Admin → Setup Wizard.
                </div>
              )}
            </div>
          </div>

          <h1
            style={{
              fontSize: 'clamp(1.75rem, 3vw, 2.35rem)',
              fontWeight: 800,
              letterSpacing: '-0.03em',
              lineHeight: 1.15,
              margin: '0 0 0.85rem',
              color: '#ffffff',
            }}
          >
            {branding
              ? `Welcome back to ${branding.name}`
              : 'One portal for attendance, academics & compliance'}
          </h1>
          <p style={{ margin: '0 0 1.75rem', color: 'rgba(203,213,225,0.88)', fontSize: '0.95rem', lineHeight: 1.6 }}>
            {isSchool
              ? 'Built for K–12 schools with daily roll-call, parent communication, leave tracking, and term reports.'
              : 'Unified sign-in for students, faculty, and administrators with role-based access and full audit trails.'}
          </p>

          <ul style={{ listStyle: 'none', padding: 0, margin: 0, display: 'grid', gap: '0.7rem' }}>
            {highlights.map((text) => (
              <li key={text} style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', fontSize: '0.85rem', color: 'rgba(226,232,240,0.92)' }}>
                <CheckCircle2 size={16} color="#34d399" style={{ flexShrink: 0 }} />
                <span>{text}</span>
              </li>
            ))}
          </ul>
        </div>

        {/* Footer note */}
        <div style={{ position: 'relative', zIndex: 1, fontSize: '0.75rem', color: 'rgba(148,163,184,0.9)', display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem' }}>
          <span>Secure multi-tenant academic platform</span>
          <button
            type="button"
            onClick={() => onNavigate('PARENT')}
            style={{
              background: 'none',
              border: 'none',
              padding: 0,
              color: '#93c5fd',
              fontSize: '0.75rem',
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            Parent Portal →
          </button>
        </div>
      </aside>

      {/* ── Right Sign-In Form Panel ── */}
      <main
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '2.5rem clamp(1.25rem, 4vw, 3rem)',
          background: '#f8fafc',
        }}
      >
        <div
          style={{
            width: '100%',
            maxWidth: 420,
            background: '#ffffff',
            border: '1px solid #e2e8f0',
            borderRadius: 20,
            padding: '2rem',
            boxShadow: '0 20px 50px rgba(15, 23, 42, 0.06)',
          }}
        >
          <div style={{ marginBottom: '1.35rem' }}>
            <h2 style={{ margin: 0, fontSize: '1.35rem', fontWeight: 800, color: '#0f172a', letterSpacing: '-0.02em' }}>
              Sign in
            </h2>
            <p style={{ margin: '0.3rem 0 0', fontSize: '0.85rem', color: '#64748b' }}>
              Choose your role and enter your campus credentials.
            </p>
          </div>

          {/* Role Switcher Tabs */}
          <div
            role="tablist"
            aria-label="Account role"
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(3, 1fr)',
              gap: '0.35rem',
              padding: '0.3rem',
              background: '#f1f5f9',
              borderRadius: 12,
              marginBottom: '1.25rem',
            }}
          >
            {roleConfig.map(({ role, label, Icon }) => {
              const active = selectedRole === role;
              return (
                <button
                  key={role}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => handleRoleTabChange(role)}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: '0.4rem',
                    padding: '0.55rem 0.5rem',
                    borderRadius: 9,
                    border: 'none',
                    cursor: 'pointer',
                    fontSize: '0.8125rem',
                    fontWeight: active ? 700 : 500,
                    background: active ? accent : 'transparent',
                    color: active ? '#ffffff' : '#475569',
                    boxShadow: active ? `0 4px 10px ${accent}44` : 'none',
                    transition: 'all 150ms ease',
                  }}
                >
                  <Icon size={14} />
                  {label}
                </button>
              );
            })}
          </div>

          <form onSubmit={handleLoginSubmit} style={{ display: 'grid', gap: '1rem' }}>
            {/* Institution Code with live logo lookup */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                <label htmlFor="login-inst-code" style={{ fontSize: '0.8rem', fontWeight: 600, color: '#334155' }}>
                  Institution Code <span style={{ color: '#94a3b8', fontWeight: 400 }}>(optional)</span>
                </label>
                {brandingState === 'FOUND' && branding && (
                  <span style={{ fontSize: '0.7rem', fontWeight: 600, color: '#059669' }}>
                    ✓ {branding.institution_type === 'SCHOOL' ? 'School' : 'College'}
                  </span>
                )}
                {brandingState === 'LOADING' && (
                  <span style={{ fontSize: '0.7rem', color: '#64748b' }}>Looking up…</span>
                )}
                {brandingState === 'NOT_FOUND' && (
                  <span style={{ fontSize: '0.7rem', color: '#dc2626' }}>Not found</span>
                )}
              </div>
              <div style={{ position: 'relative' }}>
                <Building2 size={15} color="#94a3b8" style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
                <input
                  id="login-inst-code"
                  type="text"
                  value={institutionCode}
                  onChange={(e) => setInstitutionCode(e.target.value.toUpperCase())}
                  placeholder="e.g. DEMO or STXAVIER"
                  autoComplete="organization"
                  style={{
                    width: '100%',
                    padding: '0.65rem 0.75rem 0.65rem 2.25rem',
                    borderRadius: 10,
                    border: '1px solid #cbd5e1',
                    background: '#ffffff',
                    color: '#0f172a',
                    fontSize: '0.875rem',
                    outline: 'none',
                    boxSizing: 'border-box',
                  }}
                />
              </div>
            </div>

            {/* Identifier */}
            <div>
              <label htmlFor="login-identifier" style={{ display: 'block', fontSize: '0.8rem', fontWeight: 600, color: '#334155', marginBottom: '0.35rem' }}>
                {identifierLabel}
              </label>
              <div style={{ position: 'relative' }}>
                {selectedRole === 'ADMIN' ? (
                  <Mail size={15} color="#94a3b8" style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
                ) : (
                  <User size={15} color="#94a3b8" style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
                )}
                <input
                  id="login-identifier"
                  type="text"
                  required
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  placeholder={identifierPlaceholder}
                  autoComplete="username"
                  style={{
                    width: '100%',
                    padding: '0.65rem 0.75rem 0.65rem 2.25rem',
                    borderRadius: 10,
                    border: '1px solid #cbd5e1',
                    background: '#ffffff',
                    color: '#0f172a',
                    fontSize: '0.875rem',
                    outline: 'none',
                    boxSizing: 'border-box',
                  }}
                />
              </div>
            </div>

            {/* Password */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                <label htmlFor="login-password" style={{ fontSize: '0.8rem', fontWeight: 600, color: '#334155' }}>
                  Password
                </label>
                <button
                  type="button"
                  onClick={() => setShowHelp((v) => !v)}
                  style={{ background: 'none', border: 'none', padding: 0, fontSize: '0.75rem', fontWeight: 600, color: accent, cursor: 'pointer' }}
                >
                  Forgot password?
                </button>
              </div>
              <div style={{ position: 'relative' }}>
                <Lock size={15} color="#94a3b8" style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
                <input
                  id="login-password"
                  type={showPassword ? 'text' : 'password'}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  autoComplete="current-password"
                  style={{
                    width: '100%',
                    padding: '0.65rem 2.5rem 0.65rem 2.25rem',
                    borderRadius: 10,
                    border: '1px solid #cbd5e1',
                    background: '#ffffff',
                    color: '#0f172a',
                    fontSize: '0.875rem',
                    outline: 'none',
                    boxSizing: 'border-box',
                  }}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  style={{
                    position: 'absolute',
                    right: 10,
                    top: '50%',
                    transform: 'translateY(-50%)',
                    background: 'none',
                    border: 'none',
                    color: '#64748b',
                    cursor: 'pointer',
                    display: 'flex',
                    padding: 4,
                  }}
                >
                  {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
            </div>

            {showHelp && (
              <div style={{ padding: '0.7rem 0.85rem', borderRadius: 10, background: '#f1f5f9', border: '1px solid #e2e8f0', fontSize: '0.78rem', color: '#475569', lineHeight: 1.45 }}>
                Contact your institution administrator to issue a temporary password reset. After signing in, you will be prompted to set a new password.
              </div>
            )}

            {showTotpField && (
              <div>
                <label htmlFor="login-totp" style={{ display: 'block', fontSize: '0.8rem', fontWeight: 600, color: '#334155', marginBottom: '0.35rem' }}>
                  Authenticator Code (2FA)
                </label>
                <div style={{ position: 'relative' }}>
                  <KeyRound size={15} color="#94a3b8" style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
                  <input
                    id="login-totp"
                    type="text"
                    inputMode="numeric"
                    value={totpCode}
                    onChange={(e) => setTotpCode(e.target.value)}
                    placeholder="6-digit code"
                    style={{
                      width: '100%',
                      padding: '0.65rem 0.75rem 0.65rem 2.25rem',
                      borderRadius: 10,
                      border: '1px solid #cbd5e1',
                      background: '#ffffff',
                      color: '#0f172a',
                      fontSize: '0.875rem',
                      outline: 'none',
                      boxSizing: 'border-box',
                    }}
                  />
                </div>
              </div>
            )}

            {errorMsg && (
              <div
                role="alert"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.5rem',
                  padding: '0.65rem 0.85rem',
                  borderRadius: 10,
                  background: '#fef2f2',
                  border: '1px solid #fecaca',
                  color: '#b91c1c',
                  fontSize: '0.8rem',
                  fontWeight: 500,
                }}
              >
                <AlertCircle size={15} style={{ flexShrink: 0 }} />
                <span>{errorMsg}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={isLoading}
              style={{
                width: '100%',
                padding: '0.75rem 1rem',
                borderRadius: 10,
                border: 'none',
                background: accent,
                color: '#ffffff',
                fontSize: '0.9rem',
                fontWeight: 700,
                cursor: isLoading ? 'wait' : 'pointer',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '0.45rem',
                boxShadow: `0 6px 16px ${accent}44`,
                opacity: isLoading ? 0.75 : 1,
                marginTop: '0.2rem',
              }}
            >
              <span>{isLoading ? 'Signing in…' : `Sign In as ${roleConfig.find((r) => r.role === selectedRole)?.label ?? selectedRole}`}</span>
              {!isLoading && <ArrowRight size={16} />}
            </button>
          </form>

          {SHOW_DEMO_LOGINS && (
            <div style={{ marginTop: '1.25rem', paddingTop: '1rem', borderTop: '1px solid #e2e8f0' }}>
              <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#64748b', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
                Dev Quick Sign-In
              </div>
              <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleQuickDemoLogin('STUDENT', 'EN202401', 'student123')}>
                  Student
                </button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleQuickDemoLogin('FACULTY', 'EMP101', 'faculty123')}>
                  Faculty
                </button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleQuickDemoLogin('ADMIN', 'admin@attendpulse.edu', 'admin123')}>
                  Admin
                </button>
              </div>
            </div>
          )}

          <div style={{ marginTop: '1.25rem', textAlign: 'center', fontSize: '0.78rem', color: '#64748b' }}>
            Are you a parent or guardian?{' '}
            <button
              type="button"
              onClick={() => onNavigate('PARENT')}
              style={{ background: 'none', border: 'none', padding: 0, color: accent, fontWeight: 600, cursor: 'pointer' }}
            >
              Open Parent Portal →
            </button>
          </div>
        </div>
      </main>
    </div>
  );
};
