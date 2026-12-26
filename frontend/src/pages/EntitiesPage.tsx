import { FormEvent, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api';
import type { EntitySummary } from '../types';
import { CO_MENTION_NOTE } from '../types';

const TYPES = ['', 'person', 'organization', 'location', 'event', 'brand', 'other'];

export default function EntitiesPage() {
  const [rows, setRows] = useState<EntitySummary[]>([]);
  const [q, setQ] = useState('');
  const [type, setType] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load(query = q, entityType = type) {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: '100' });
      if (query) params.set('q', query);
      if (entityType) params.set('type', entityType);
      setRows(await api<EntitySummary[]>(`/api/v1/entities?${params.toString()}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load entities.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load('', ''); }, []);

  function search(event: FormEvent) {
    event.preventDefault();
    load(q, type);
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Phase 6 - Ecosystem</p>
          <h1>Entity profiles</h1>
          <p className="muted">
            People, organisations, locations, events and brands with mentions, topics, expert evidence, curated relationships and collaboration
            evidence. Extracted mentions remain labelled auto-extracted and separate from verified facts.
          </p>
        </div>
      </header>

      <p className="fine-print">{CO_MENTION_NOTE} No audience statistics or demographic attributes are stored or inferred on entity profiles.</p>

      <form className="filters" onSubmit={search}>
        <input placeholder="Search entity name or alias..." value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search entities" />
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Filter by entity type">
          {TYPES.map((t) => <option key={t} value={t}>{t ? t[0].toUpperCase() + t.slice(1) : 'All types'}</option>)}
        </select>
        <button className="button" type="submit">Search</button>
      </form>

      {error && <div className="alert error">{error}</div>}
      {loading ? <div className="loading">Loading entities...</div> : rows.length === 0 ? (
        <div className="empty">
          No entities match these filters. The seed includes only conservative gazetteer organisations; people are added only from curated,
          source-backed evidence.
        </div>
      ) : (
        <section className="entity-grid">
          {rows.map((entity) => (
            <Link key={entity.id} to={`/entities/${entity.id}`} className="broadcast-card">
              <div className="station-card-top">
                <span className="badge">{entity.entity_type}</span>
                <span className="fine-print">{entity.verification_status}</span>
              </div>
              <h2>{entity.canonical_name}</h2>
              {entity.name_ar && <p className="arabic" lang="ar" dir="rtl">{entity.name_ar}</p>}
              {entity.name_fr && <p className="muted">{entity.name_fr}</p>}
              <p className="fine-print">
                {entity.mention_count} accessible gazetteer mention{entity.mention_count === 1 ? '' : 's'} <span className="badge">auto-extracted</span>
              </p>
            </Link>
          ))}
        </section>
      )}
    </div>
  );
}
