import { FormEvent, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { formatDuration } from '../api';
import type { Broadcast } from '../types';

export default function ArchivePage() {
  const [rows, setRows] = useState<Broadcast[]>([]);
  const [q, setQ] = useState('');
  const [loading, setLoading] = useState(true);

  async function load(query = q) {
    setLoading(true);
    const params = new URLSearchParams();
    if (query) params.set('q', query);
    const response = await fetch(`/api/v1/broadcasts?${params.toString()}`, { credentials: 'include' });
    const payload = await response.json();
    if (response.ok) setRows(payload.data);
    setLoading(false);
  }

  useEffect(() => { load(''); }, []);

  function search(event: FormEvent) {
    event.preventDefault();
    load(q);
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Archive</p>
          <h1>Broadcast archive</h1>
          <p className="muted">Public broadcasts and your own recordings. Transcript search operates on the stored text; timestamps open with the broadcast.</p>
        </div>
      </header>
      <form className="filters" onSubmit={search}>
        <input placeholder="Search title, description or transcript…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search broadcasts" />
        <button className="button" type="submit">Search</button>
      </form>
      {loading ? <div className="loading">Loading broadcasts…</div> : rows.length === 0 ? (
        <div className="empty">No broadcasts found. Processed recordings with public visibility or recordings you own appear here.</div>
      ) : (
        <section className="broadcast-grid">
          {rows.map((b) => (
            <Link key={b.id} to={`/broadcasts/${b.id}`} className="broadcast-card">
              <div className="station-card-top">
                <span className={`badge visibility-${b.visibility}`}>{b.visibility}</span>
                {b.has_transcript && <span className="badge verified">transcript</span>}
              </div>
              <h2>{b.title}</h2>
              <p className="muted">{b.station_name || 'Unknown station'}</p>
              <div className="chips">
                {b.broadcast_date && <span className="chip">{b.broadcast_date}</span>}
                {b.duration_ms ? <span className="chip">{formatDuration(b.duration_ms)}</span> : null}
                {b.language_code && <span className="chip">{b.language_code}</span>}
              </div>
              {b.description && <p className="excerpt">{b.description}</p>}
            </Link>
          ))}
        </section>
      )}
    </div>
  );
}
