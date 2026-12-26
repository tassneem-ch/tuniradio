import { useEffect, useState } from 'react';
import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import { api, ApiError } from './api';
import type { LoginResponse, User } from './types';
import ArchivePage from './pages/ArchivePage';
import BroadcastPage from './pages/BroadcastPage';
import CollaborationsPage from './pages/CollaborationsPage';
import DashboardPage from './pages/DashboardPage';
import EntitiesPage from './pages/EntitiesPage';
import EntityPage from './pages/EntityPage';
import ExpertsPage from './pages/ExpertsPage';
import GraphPage from './pages/GraphPage';
import JobsPage from './pages/JobsPage';
import LoginPage from './pages/LoginPage';
import RecommendationsPage from './pages/RecommendationsPage';
import StationsPage from './pages/StationsPage';
import SubmitPage from './pages/SubmitPage';

const NAV = [
  { to: '/', label: 'Dashboard', end: true },
  { to: '/stations', label: 'Stations' },
  { to: '/submit', label: 'Submit audio' },
  { to: '/jobs', label: 'Jobs' },
  { to: '/archive', label: 'Archive' },
  { to: '/recommendations', label: 'Recommendations' },
  { to: '/collaborations', label: 'Collaborations' },
  { to: '/experts', label: 'Experts' },
  { to: '/entities', label: 'Entities' },
  { to: '/graph', label: 'Network' },
];

function Shell({ user, onLogout, children }: { user: User; onLogout: () => void; children: React.ReactNode }) {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark small">TR</div>
          <div>
            <strong>TuniRadio</strong>
            <span>Radio intelligence</span>
          </div>
        </div>
        <nav aria-label="Main navigation">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-footer">
          <div className="user-chip">
            <strong>{user.display_name || user.email}</strong>
            <span>{user.role}</span>
          </div>
          <button className="button small ghost" onClick={onLogout}>Sign out</button>
        </div>
      </aside>
      <main className="main-content">{children}</main>
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  useEffect(() => {
    api<{ user: User | null }>('/api/v1/auth/me')
      .then((data) => setUser(data.user))
      .catch(() => setUser(null));
  }, []);

  function onLogin(response: LoginResponse) {
    setUser(response.user);
  }

  async function logout() {
    try {
      await api('/api/v1/auth/logout', { method: 'POST' });
    } catch (err) {
      if (!(err instanceof ApiError)) console.error(err);
    }
    setUser(null);
  }

  if (user === undefined) {
    return <div className="app-loading">Loading TuniRadio…</div>;
  }
  if (user === null) {
    return <LoginPage onLogin={onLogin} />;
  }
  return (
    <Shell user={user} onLogout={logout}>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/stations" element={<StationsPage />} />
        <Route path="/submit" element={<SubmitPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/archive" element={<ArchivePage />} />
        <Route path="/broadcasts/:id" element={<BroadcastPage user={user} />} />
        <Route path="/recommendations" element={<RecommendationsPage user={user} />} />
        <Route path="/collaborations" element={<CollaborationsPage user={user} />} />
        <Route path="/experts" element={<ExpertsPage />} />
        <Route path="/entities" element={<EntitiesPage />} />
        <Route path="/entities/:id" element={<EntityPage user={user} />} />
        <Route path="/graph" element={<GraphPage user={user} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  );
}
