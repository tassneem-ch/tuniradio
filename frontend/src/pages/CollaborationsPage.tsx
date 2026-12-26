import { FormEvent, useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api';
import type { Collaboration, EntitySummary, Source, Station, User } from '../types';

const STATUSES = ['proposed', 'active', 'completed', 'cancelled'];
const VERIFICATION = ['unverified', 'source_reported', 'verified', 'disputed', 'rejected'];
const TYPES = ['station_org', 'station_station', 'expert_station', 'brand_station', 'programme', 'other'];

const EXPECTED_ENTITY: Record<string, string> = {
  station_org: 'organization',
  expert_station: 'person',
  brand_station: 'brand',
};

function partnerKindFor(type: string): 'station' | 'entity' {
  return type === 'station_station' ? 'station' : 'entity';
}

export default function CollaborationsPage({ user }: { user: User }) {
  const isAdmin = user.role === 'admin';
  const [rows, setRows] = useState<Collaboration[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const [sources, setSources] = useState<Source[]>([]);
  const [stations, setStations] = useState<Station[]>([]);
  const [entities, setEntities] = useState<EntitySummary[]>([]);
  const [showForm, setShowForm] = useState(false);

  const [stationId, setStationId] = useState('');
  const [collabType, setCollabType] = useState('station_org');
  const [partnerKind, setPartnerKind] = useState<'station' | 'entity'>('entity');
  const [partnerStationId, setPartnerStationId] = useState('');
  const [partnerEntityId, setPartnerEntityId] = useState('');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [status, setStatus] = useState('proposed');
  const [verification, setVerification] = useState('unverified');
  const [sourceId, setSourceId] = useState('');
  const [evidenceUrl, setEvidenceUrl] = useState('');
  const [startedAt, setStartedAt] = useState('');
  const [endedAt, setEndedAt] = useState('');

  const sourceNames = useMemo(() => Object.fromEntries(sources.map((s) => [s.id, s.name])), [sources]);

  const load = useCallback(async (nextStatus = statusFilter) => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (nextStatus) params.set('status', nextStatus);
      setRows(await api<Collaboration[]>(`/api/v1/collaborations?${params.toString()}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load collaborations.');
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    load('');
    api<Source[]>('/api/v1/sources').then(setSources).catch(() => undefined);
    if (isAdmin) {
      api<Station[]>('/api/v1/stations?limit=100').then(setStations).catch(() => undefined);
      api<EntitySummary[]>('/api/v1/entities?limit=100').then(setEntities).catch(() => undefined);
    }
  }, []);

  function changeType(next: string) {
    setCollabType(next);
    const kind = partnerKindFor(next);
    setPartnerKind(kind);
    if (kind === 'station') setPartnerEntityId('');
  }

  const expectedEntityType = EXPECTED_ENTITY[collabType];
  const partnerEntityOptions = expectedEntityType
    ? entities.filter((entity) => entity.entity_type === expectedEntityType)
    : entities;

  async function create(event: FormEvent) {
    event.preventDefault();
    setBusy('create');
    setError(null);
    setInfo(null);
    try {
      if (!stationId) throw new ApiError('Select the station that is part of the collaboration.');
      if (partnerKind === 'station' && !partnerStationId) throw new ApiError('Select a partner station.');
      if (partnerKind === 'entity' && !partnerEntityId) throw new ApiError('Select a partner entity.');
      if (!title.trim()) throw new ApiError('Title is required.');
      const payload: Record<string, unknown> = {
        station_id: stationId,
        collaboration_type: collabType,
        title: title.trim(),
        status,
        verification_status: verification,
      };
      if (partnerKind === 'station') payload.partner_station_id = partnerStationId;
      else payload.partner_entity_id = partnerEntityId;
      if (description.trim()) payload.description = description.trim();
      if (sourceId) payload.source_id = sourceId;
      if (evidenceUrl.trim()) payload.evidence_url = evidenceUrl.trim();
      if (startedAt) payload.started_at = startedAt;
      if (endedAt) payload.ended_at = endedAt;
      await api<Collaboration>('/api/v1/collaborations', { method: 'POST', body: JSON.stringify(payload) });
      setInfo('Confirmed collaboration record saved. It is separate from any recommendation.');
      setTitle('');
      setDescription('');
      setEvidenceUrl('');
      setSourceId('');
      setStartedAt('');
      setEndedAt('');
      setPartnerStationId('');
      setPartnerEntityId('');
      setStatus('proposed');
      setVerification('unverified');
      setShowForm(false);
      await load(statusFilter);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to create collaboration.');
    } finally {
      setBusy(null);
    }
  }

  async function patch(id: string, body: Record<string, unknown>) {
    setBusy(id);
    setError(null);
    setInfo(null);
    try {
      const updated = await api<Collaboration>(`/api/v1/collaborations/${id}`, {
        method: 'PATCH',
        body: JSON.stringify(body),
      });
      setRows((current) => current.map((row) => (row.id === id ? updated : row)).filter((row) => !statusFilter || row.status === statusFilter));
      setInfo('Collaboration record updated.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to update collaboration.');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Phase 6 - Ecosystem</p>
          <h1>Confirmed collaborations</h1>
          <p className="muted">
            Recorded or curated collaboration records backed by a source or evidence URL. These are separate from
            <Link to="/recommendations"> rule-based recommendations</Link>; accepting a suggestion never creates a row here.
          </p>
        </div>
        {isAdmin && (
          <button className="button primary" type="button" onClick={() => setShowForm((v) => !v)}>
            {showForm ? 'Close form' : 'Record collaboration'}
          </button>
        )}
      </header>

      <p className="fine-print">
        Public read; admin-only writes. {!isAdmin && 'You are viewing the public record in read-only mode.'} Only an admin can create or edit
        confirmed collaboration records, and verified records require a registered source or evidence URL.
      </p>

      {error && <div className="alert error">{error}</div>}
      {info && <div className="alert success">{info}</div>}

      {isAdmin && showForm && (
        <form className="panel stack" onSubmit={create}>
          <div className="panel-head"><h2>Record a confirmed collaboration</h2><span className="badge">admin only</span></div>
          <div className="form-row">
            <label>Station
              <select value={stationId} onChange={(e) => setStationId(e.target.value)} required>
                <option value="">Select station...</option>
                {stations.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </label>
            <label>Collaboration type
              <select value={collabType} onChange={(e) => changeType(e.target.value)}>
                {TYPES.map((t) => <option key={t} value={t}>{t.replace(/_/g, ' ')}</option>)}
              </select>
            </label>
          </div>
          <div className="form-row">
            <label>Partner kind
              <select
                value={partnerKind}
                onChange={(e) => setPartnerKind(e.target.value as 'station' | 'entity')}
                disabled={collabType === 'station_station'}
              >
                <option value="entity">Entity (organisation, person or brand)</option>
                <option value="station">Station</option>
              </select>
            </label>
            {partnerKind === 'station' ? (
              <label>Partner station
                <select value={partnerStationId} onChange={(e) => setPartnerStationId(e.target.value)} required>
                  <option value="">Select partner station...</option>
                  {stations.filter((s) => s.id !== stationId).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </label>
            ) : (
              <label>Partner entity {expectedEntityType ? `(${expectedEntityType})` : ''}
                <select value={partnerEntityId} onChange={(e) => setPartnerEntityId(e.target.value)} required>
                  <option value="">Select partner entity...</option>
                  {partnerEntityOptions.map((e) => <option key={e.id} value={e.id}>{e.canonical_name} ({e.entity_type})</option>)}
                </select>
              </label>
            )}
          </div>
          <label>Title
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} required placeholder="What was confirmed and with whom?" />
          </label>
          <label>Description
            <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} maxLength={2000} placeholder="Optional factual description; no audience estimates." />
          </label>
          <div className="form-row">
            <label>Status
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
            <label>Verification status
              <select value={verification} onChange={(e) => setVerification(e.target.value)}>
                {VERIFICATION.map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
            </label>
          </div>
          <div className="form-row">
            <label>Registered source (evidence)
              <select value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
                <option value="">No source selected</option>
                {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </label>
            <label>Evidence URL
              <input value={evidenceUrl} onChange={(e) => setEvidenceUrl(e.target.value)} type="url" maxLength={500} placeholder="https://..." />
            </label>
          </div>
          <div className="form-row">
            <label>Started at
              <input value={startedAt} onChange={(e) => setStartedAt(e.target.value)} type="date" />
            </label>
            <label>Ended at
              <input value={endedAt} onChange={(e) => setEndedAt(e.target.value)} type="date" />
            </label>
          </div>
          <p className="fine-print">A verified collaboration requires a registered source or evidence URL. No audience statistics are collected or displayed.</p>
          <div className="button-row">
            <button className="button primary" type="submit" disabled={busy === 'create'}>{busy === 'create' ? 'Saving...' : 'Save collaboration'}</button>
            <button className="button" type="button" onClick={() => setShowForm(false)}>Cancel</button>
          </div>
        </form>
      )}

      <div className="filters">
        <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); load(e.target.value); }} aria-label="Filter collaborations by status">
          <option value="">All statuses</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </div>

      {loading ? <div className="loading">Loading collaborations...</div> : rows.length === 0 ? (
        <div className="empty">
          No confirmed collaborations are recorded yet. Recommendations are suggestions only; an admin records a collaboration here only when there is
          source-backed evidence.
        </div>
      ) : (
        <section className="card-list">
          {rows.map((row) => {
            const partnerName = row.partner_station?.name || row.partner_entity?.canonical_name || 'Unknown partner';
            return (
              <article className="panel stack" key={row.id}>
                <div className="panel-head">
                  <div>
                    <span className="badge">{row.collaboration_type.replace(/_/g, ' ')}</span>{' '}
                    <span className={`badge status-collab-${row.status}`}>{row.status}</span>{' '}
                    <span className="badge">{row.verification_status}</span>
                    <h2>{row.title}</h2>
                  </div>
                  <span className="fine-print">recorded {row.created_at ? new Date(row.created_at).toLocaleDateString() : ''}</span>
                </div>
                <p className="relationship-line">
                  {row.station?.name || 'Unknown station'} <span className="arrow">&lt;-&gt;</span>{' '}
                  {row.partner_station ? (
                    row.partner_station.name
                  ) : row.partner_entity ? (
                    <Link to={`/entities/${row.partner_entity.id}`}>{partnerName}</Link>
                  ) : partnerName}
                </p>
                {row.description && <p>{row.description}</p>}
                <dl className="facts compact">
                  {row.started_at && <div><dt>Started</dt><dd>{row.started_at}</dd></div>}
                  {row.ended_at && <div><dt>Ended</dt><dd>{row.ended_at}</dd></div>}
                  {row.source_id && (
                    <div>
                      <dt>Source</dt>
                      <dd>{sourceNames[row.source_id] || <span className="mono">{row.source_id}</span>}</dd>
                    </div>
                  )}
                  {row.evidence_url && (
                    <div>
                      <dt>Evidence URL</dt>
                      <dd><a href={row.evidence_url} target="_blank" rel="noreferrer noopener">{row.evidence_url}</a></dd>
                    </div>
                  )}
                </dl>
                {isAdmin && (
                  <div className="button-row admin-row">
                    <label className="inline-label">Status
                      <select
                        value={row.status}
                        disabled={busy === row.id}
                        onChange={(e) => patch(row.id, { status: e.target.value })}
                      >
                        {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                    </label>
                    <label className="inline-label">Verification
                      <select
                        value={row.verification_status}
                        disabled={busy === row.id}
                        onChange={(e) => patch(row.id, { verification_status: e.target.value })}
                      >
                        {VERIFICATION.map((v) => <option key={v} value={v}>{v}</option>)}
                      </select>
                    </label>
                  </div>
                )}
              </article>
            );
          })}
        </section>
      )}
    </div>
  );
}
