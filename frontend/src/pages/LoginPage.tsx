import { FormEvent, useState } from 'react';
import { api, ApiError } from '../api';
import type { LoginResponse } from '../types';

export default function LoginPage({ onLogin }: { onLogin: (response: LoginResponse) => void }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const response = await api<LoginResponse>('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      });
      onLogin(response);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to sign in.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-shell">
      <section className="login-card">
        <div className="brand-mark">TR</div>
        <p className="eyebrow">Tunisian Radio Intelligence</p>
        <h1>Welcome to TuniRadio</h1>
        <p className="muted">Sign in to manage the radio registry, submit broadcasts and review transcripts.</p>
        <form onSubmit={submit} className="stack">
          <label>
            Email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required />
          </label>
          <label>
            Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </label>
          {error && <div className="alert error" role="alert">{error}</div>}
          <button className="button primary" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <p className="fine-print">Accounts are created by an administrator. Registration is closed by default.</p>
      </section>
    </main>
  );
}
