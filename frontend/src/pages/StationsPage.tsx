import { FormEvent, useEffect, useState } from 'react';
import { api, ApiError } from '../api';
import type { Station } from '../types';

const TYPES = ['', 'public', 'private', 'associative', 'community', 'online', 'other'];

export default function StationsPage() {
  const [stations, setStations] = useState<Station[]>([]);
  const [q, setQ] = useState('');
  const [type, setType] = useState('');
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<Station | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load(query = q, stationType = type) {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (query) params.set('q', query);
      if (stationType) params.set('type', stationType);
      const response = await fetch(`/api/v1/stations?${params.toString()}`, { credentials: 'include' });
      const payload = await response.json();
      if (!response.ok) throw new ApiError(payload?.error?.message || 'Unable to load stations.');
      setStations(payload.data);
      setTotal(payload.meta.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load stations.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load('', ''); }, []);

  function search(event: FormEvent) {
    event.preventDefault();
    load(q, type);
  }

  async function openStation(slug: string) {
    try {
      const detail = await api<Station>(`/api/v1/stations/${slug}`);
      setSelected(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load station.');
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Registry</p>
          <h1>Radio directory</h1>
          <p className="muted">Curated metadata with per-field provenance, verification status and source links. Missing fields are left unavailable.</p>
        </div>
        <span className="pill">{total} stations</span>
      </header>

      <form className="filters" onSubmit={search}>
        <input placeholder="Search name, alias or description…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search stations" />
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Station type">
          {TYPES.map((t) => <option key={t} value={t}>{t ? t[0].toUpperCase() + t.slice(1) : 'All types'}</option>)}
        </select>
        <button className="button" type="submit">Search</button>
      </form>

      {error && <div className="alert error">{error}</div>}
      {loading ? <div className="loading">Loading stations…</div> : (
        <div className="directory-layout">
          <section className="station-grid" aria-label="Stations">
            {stations.length === 0 ? <div className="empty">No stations match these filters.</div> : stations.map((station) => (
              <button key={station.id} className={`station-card ${selected?.id === station.id ? 'selected' : ''}`} onClick={() => openStation(station.slug)}>
                <div className="station-card-top">
                  <span className={`badge type-${station.station_type}`}>{station.station_type}</span>
                  <span className="muted">{station.status}</span>
                </div>
                <h3>{station.name}</h3>
                {station.name_ar && <p className="arabic" lang="ar" dir="rtl">{station.name_ar}</p>}
                <div className="chips">
                  {station.languages.map((lang) => <span key={lang} className="chip">{lang}</span>)}
                  {station.region_codes.map((region) => <span key={region} className="chip muted-chip">{region}</span>)}
                </div>
                <p className="fine-print">{station.claims_count} source claim{station.claims_count === 1 ? '' : 's'}</p>
              </button>
            ))}
          </section>

          <aside className="detail-panel">
            {!selected ? (
              <div className="empty">Select a station to view its verified fields, claims and source links.</div>
            ) : (
              <>
                <p className="eyebrow">Station profile</p>
                <h2>{selected.name}</h2>
                {selected.name_ar && <p className="arabic" lang="ar" dir="rtl">{selected.name_ar}</p>}
                <p className="muted">{selected.description || 'No verified description is available yet.'}</p>
                <dl className="facts">
                  <div><dt>Type</dt><dd>{selected.station_type}</dd></div>
                  <div><dt>Status</dt><dd>{selected.status}</dd></div>
                  <div><dt>Headquarters</dt><dd>{selected.headquarters || 'Unavailable'}</dd></div>
                  <div><dt>Website</dt><dd>{selected.website_url ? <a href={selected.website_url} target="_blank" rel="noreferrer">{selected.website_url}</a> : 'Unavailable'}</dd></div>
                  <div><dt>Last verified</dt><dd>{selected.last_verified_at ? new Date(selected.last_verified_at).toLocaleDateString() : 'Not recorded'}</dd></div>
                </dl>
                <h3>Source claims</h3>
                <div className="claim-list">
                  {(selected.claims || []).map((claim) => (
                    <div key={claim.id} className="claim">
                      <div><strong>{claim.field_name}</strong> <span className={`badge verify-${claim.verification_status}`}>{claim.verification_status}</span></div>
                      <div className="claim-value">{String(claim.value)}</div>
                      <div className="fine-print">{claim.origin} · {claim.checked_at ? new Date(claim.checked_at).toLocaleDateString() : 'date unknown'}{claim.source_url ? <> · <a href={claim.source_url} target="_blank" rel="noreferrer">source</a></> : null}</div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
