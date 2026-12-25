import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError, formatBytes, formatDuration } from '../api';
import type { Overview } from '../types';

export default function DashboardPage() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Overview>('/api/v1/analytics/overview')
      .then(setOverview)
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Unable to load dashboard.'));
  }, []);

  if (error) return <div className="alert error">{error}</div>;
  if (!overview) return <div className="loading">Loading dashboard…</div>;

  const { totals, usage } = overview;
  const jobUsage = Math.min(100, Math.round((usage.jobs_today / Math.max(1, usage.daily_job_limit)) * 100));
  const storageUsage = Math.min(100, Math.round((usage.storage_bytes / Math.max(1, usage.storage_limit_bytes)) * 100));

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Overview</p>
          <h1>Radio intelligence dashboard</h1>
          <p className="muted">Live counts from the registry and processing pipeline. Empty states are shown as zero, never invented.</p>
        </div>
        <Link className="button primary" to="/submit">Submit audio</Link>
      </header>

      <section className="metric-grid" aria-label="Key metrics">
        <article className="metric-card">
          <span className="metric-label">Registered stations</span>
          <strong>{totals.stations}</strong>
          <Link to="/stations">Open directory →</Link>
        </article>
        <article className="metric-card">
          <span className="metric-label">Processed broadcasts</span>
          <strong>{totals.processed_broadcasts}</strong>
          <Link to="/archive">Browse archive →</Link>
        </article>
        <article className="metric-card">
          <span className="metric-label">Audio duration processed</span>
          <strong>{formatDuration(totals.audio_duration_ms)}</strong>
          <span className="metric-note">Completed transcripts only</span>
        </article>
        <article className="metric-card">
          <span className="metric-label">Jobs today</span>
          <strong>{usage.jobs_today} / {usage.daily_job_limit}</strong>
          <div className="progress" aria-label="Daily job quota"><span style={{ width: `${jobUsage}%` }} /></div>
        </article>
      </section>

      <section className="two-col">
        <article className="panel">
          <div className="panel-head">
            <h2>Usage and zero-cost guard</h2>
            <Link to="/jobs">All jobs →</Link>
          </div>
          <div className="usage-row">
            <div>
              <span className="metric-label">Original audio storage</span>
              <strong>{formatBytes(usage.storage_bytes)} / {formatBytes(usage.storage_limit_bytes)}</strong>
            </div>
            <div className="progress wide"><span style={{ width: `${storageUsage}%` }} /></div>
          </div>
          <p className="fine-print">Uploads stop before quota exhaustion; queued work is never silently deleted or moved to a paid provider.</p>
          <div className="panel-head" style={{ marginTop: 24 }}>
            <h2>Recent jobs</h2>
            <Link to="/jobs">View all →</Link>
          </div>
          {overview.recent_jobs.length === 0 ? (
            <div className="empty">No processing jobs yet. Upload or record a broadcast to start.</div>
          ) : (
            <ul className="simple-list">
              {overview.recent_jobs.map((job) => (
                <li key={job.id}>
                  <span className={`badge status-${job.status}`}>{job.status}</span>
                  <span className="mono">{job.id.slice(0, 8)}</span>
                  <span className="muted">{job.progress_pct}%</span>
                </li>
              ))}
            </ul>
          )}
        </article>

        <article className="panel">
          <div className="panel-head">
            <h2>Recently added broadcasts</h2>
            <Link to="/archive">Archive →</Link>
          </div>
          {overview.recent_broadcasts.length === 0 ? (
            <div className="empty">No broadcasts yet. A public or own broadcast appears here after submission.</div>
          ) : (
            <ul className="broadcast-list">
              {overview.recent_broadcasts.map((b) => (
                <li key={b.id}>
                  <Link to={`/broadcasts/${b.id}`}>{b.title}</Link>
                  <span className="muted">{b.station_name || 'Unknown station'} · {b.visibility}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="coming-soon">
            <h3>Most discussed topics</h3>
            {overview.topics.length === 0 ? <p>No topic analysis yet. Process a broadcast to populate deterministic topic extraction.</p> : (
              <ul className="rank-list">
                {overview.topics.map((t) => (
                  <li key={t.slug}><Link to={`/archive?topic=${t.slug}`}>{t.name}</Link><span>{t.count} broadcast{t.count === 1 ? '' : 's'}</span></li>
                ))}
              </ul>
            )}
            <h3 style={{ marginTop: 14 }}>Most mentioned organisations</h3>
            {overview.organizations.length === 0 ? <p>No organisation mentions extracted yet.</p> : (
              <ul className="rank-list">
                {overview.organizations.map((o) => <li key={o.id}><span>{o.name}</span><span>{o.count} mention{o.count === 1 ? '' : 's'}</span></li>)}
              </ul>
            )}
            <p className="fine-print">{overview.phase_note}</p>
          </div>
        </article>
      </section>
    </div>
  );
}
