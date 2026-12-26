import { FormEvent, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { formatDuration } from '../api';
import type { Broadcast, EntitySummary, Topic } from '../types';

export default function ArchivePage() {
  const [searchParams] = useSearchParams();
  const [rows, setRows] = useState<Broadcast[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [entities, setEntities] = useState<EntitySummary[]>([]);
  const [q, setQ] = useState('');
  const [topic, setTopic] = useState(searchParams.get('topic') || '');
  const [entityId, setEntityId] = useState(searchParams.get('entity_id') || '');
  const [loading, setLoading] = useState(true);

  async function load(query = q, topicSlug = topic, entity = entityId) {
    setLoading(true);
    const params = new URLSearchParams();
    if (query) params.set('q', query);
    if (topicSlug) params.set('topic', topicSlug);
    if (entity) params.set('entity_id', entity);
    const response = await fetch(`/api/v1/broadcasts?${params.toString()}`, { credentials: 'include' });
    const payload = await response.json();
    if (response.ok) setRows(payload.data);
    setLoading(false);
  }

  useEffect(() => {
    fetch('/api/v1/topics', { credentials: 'include' }).then((r) => r.json()).then((payload) => setTopics(payload.data || [])).catch(() => undefined);
    fetch('/api/v1/entities?limit=100', { credentials: 'include' }).then((r) => r.json()).then((payload) => setEntities(payload.data || [])).catch(() => undefined);
    load('', searchParams.get('topic') || '', searchParams.get('entity_id') || '');
  }, []);

  function search(event: FormEvent) {
    event.preventDefault();
    load(q, topic, entityId);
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
        <select value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Filter by topic">
          <option value="">All topics</option>
          {topics.map((t) => <option key={t.slug} value={t.slug}>{t.name_en} ({t.broadcast_count})</option>)}
        </select>
        <select value={entityId} onChange={(e) => setEntityId(e.target.value)} aria-label="Filter by entity">
          <option value="">All entities</option>
          {entities.map((e) => <option key={e.id} value={e.id}>{e.canonical_name} ({e.mention_count})</option>)}
        </select>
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
