import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api';
import type { Job } from '../types';

const ACTIVE = ['queued', 'processing', 'transcribing', 'analyzing'];

export default function JobsPage() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);

  async function load() {
    try {
      const rows = await api<Job[]>('/api/v1/jobs?limit=100');
      setJobs(rows);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load jobs.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, []);

  async function act(job: Job, action: 'cancel' | 'retry') {
    setBusyId(job.id);
    setError(null);
    try {
      await api<Job>(`/api/v1/jobs/${job.id}/${action}`, {
        method: 'POST',
        body: action === 'cancel' ? JSON.stringify({ reason: 'Cancelled from jobs page' }) : undefined,
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `Unable to ${action} job.`);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Processing</p>
          <h1>Processing jobs</h1>
          <p className="muted">Durable job records. Queued work survives restarts, retries and quota pauses.</p>
        </div>
        <Link className="button primary" to="/submit">Submit audio</Link>
      </header>
      {error && <div className="alert error" role="alert">{error}</div>}
      {loading ? <div className="loading">Loading jobs…</div> : jobs.length === 0 ? (
        <div className="empty">No jobs yet. Submit an audio recording to create one.</div>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr><th>Job</th><th>Status</th><th>Progress</th><th>Attempts</th><th>Created</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td><span className="mono">{job.id.slice(0, 8)}</span><div className="fine-print">{job.error_code || job.blocked_reason || '—'}</div></td>
                  <td><span className={`badge status-${job.status}`}>{job.status}</span></td>
                  <td>
                    <div className="progress"><span style={{ width: `${job.progress_pct}%` }} /></div>
                    <span className="fine-print">{job.progress_pct}%</span>
                  </td>
                  <td>{job.attempts}/{job.max_attempts}</td>
                  <td>{job.created_at ? new Date(job.created_at).toLocaleString() : '—'}</td>
                  <td className="actions">
                    {job.status === 'queued' && <button className="button small" disabled={busyId === job.id} onClick={() => act(job, 'cancel')}>Cancel</button>}
                    {job.status === 'failed' && <button className="button small" disabled={busyId === job.id} onClick={() => act(job, 'retry')}>Retry</button>}
                    {job.status === 'completed' && <Link className="button small primary" to={`/broadcasts/${job.broadcast_id}`}>Open</Link>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="fine-print">Auto-refreshes every 3 seconds while this page is open. The worker process is separate; start it with <span className="mono">flask worker-once</span> in development or the configured remote worker in deployment.</p>
    </div>
  );
}
