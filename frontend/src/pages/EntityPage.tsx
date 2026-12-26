import { FormEvent, useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, ApiError, formatTime } from '../api';
import type {
  Broadcast,
  EntityDetail,
  EntitySummary,
  Source,
  Topic,
  TranscriptSegment,
  User,
} from '../types';
import { CO_MENTION_NOTE, EVIDENCE_DISCLAIMER, EXPERTISE_RULE } from '../types';

const REL_TYPES = ['guest_on', 'host_of', 'member_of', 'partner_with', 'works_with', 'affiliated_with', 'located_in', 'covers'];
const VERIFICATION = ['unverified', 'source_reported', 'verified', 'disputed', 'rejected'];

export default function EntityPage({ user }: { user: User }) {
  const { id } = useParams();
  const canCurate = user.role === 'admin' || user.role === 'researcher';
  const [entity, setEntity] = useState<EntityDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const [topics, setTopics] = useState<Topic[]>([]);
  const [sources, setSources] = useState<Source[]>([]);
  const [allEntities, setAllEntities] = useState<EntitySummary[]>([]);
  const [broadcasts, setBroadcasts] = useState<Broadcast[]>([]);

  const [exTopic, setExTopic] = useState('');
  const [exKeyword, setExKeyword] = useState('');
  const [exMode, setExMode] = useState<'public_source' | 'interview'>('public_source');
  const [exSourceId, setExSourceId] = useState('');
  const [exBroadcastId, setExBroadcastId] = useState('');
  const [exSegments, setExSegments] = useState<TranscriptSegment[]>([]);
  const [exSegmentId, setExSegmentId] = useState('');

  const [relTarget, setRelTarget] = useState('');
  const [relType, setRelType] = useState('guest_on');
  const [relDescription, setRelDescription] = useState('');
  const [relBroadcastId, setRelBroadcastId] = useState('');
  const [relSourceId, setRelSourceId] = useState('');
  const [relVerification, setRelVerification] = useState('source_reported');

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      setEntity(await api<EntityDetail>(`/api/v1/entities/${id}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load entity profile.');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (!canCurate) return;
    api<Topic[]>('/api/v1/topics').then(setTopics).catch(() => undefined);
    api<Source[]>('/api/v1/sources').then(setSources).catch(() => undefined);
    api<EntitySummary[]>('/api/v1/entities?limit=100').then(setAllEntities).catch(() => undefined);
    api<Broadcast[]>('/api/v1/broadcasts?limit=100').then(setBroadcasts).catch(() => undefined);
  }, [canCurate]);

  async function loadSegments(broadcastId: string) {
    setExBroadcastId(broadcastId);
    setExSegmentId('');
    setExSegments([]);
    if (!broadcastId) return;
    try {
      const detail = await api<Broadcast>(`/api/v1/broadcasts/${broadcastId}`);
      setExSegments(detail.segments || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load transcript segments for that broadcast.');
    }
  }

  async function addExpertise(event: FormEvent) {
    event.preventDefault();
    if (!id) return;
    setBusy('expertise');
    setError(null);
    setInfo(null);
    try {
      const payload: Record<string, unknown> = {};
      if (exTopic) payload.topic_slug = exTopic;
      if (exKeyword.trim()) payload.keyword = exKeyword.trim();
      if (!payload.topic_slug && !payload.keyword) {
        throw new ApiError('Choose a topic or enter a keyword.');
      }
      if (exMode === 'public_source') {
        if (!exSourceId) throw new ApiError('Choose a registered public source as evidence.');
        payload.source_id = exSourceId;
      } else {
        if (!exBroadcastId || !exSegmentId) throw new ApiError('Choose an interview broadcast and its supporting segment.');
        payload.broadcast_id = exBroadcastId;
        payload.evidence_segment_id = exSegmentId;
      }
      await api(`/api/v1/entities/${id}/expertise`, { method: 'POST', body: JSON.stringify(payload) });
      setInfo('Expertise recorded as verified only because evidence was attached. Incidental mentions cannot be recorded here.');
      setExTopic('');
      setExKeyword('');
      setExSourceId('');
      setExBroadcastId('');
      setExSegmentId('');
      setExSegments([]);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to record expertise.');
    } finally {
      setBusy(null);
    }
  }

  async function addRelationship(event: FormEvent) {
    event.preventDefault();
    if (!id) return;
    setBusy('relationship');
    setError(null);
    setInfo(null);
    try {
      if (!relTarget) throw new ApiError('Choose a target entity.');
      if (!relBroadcastId && !relSourceId) {
        throw new ApiError('Attach at least one evidence link: a broadcast or a registered source.');
      }
      const payload: Record<string, unknown> = {
        target_entity_id: relTarget,
        relationship_type: relType,
        verification_status: relVerification,
      };
      if (relDescription.trim()) payload.description = relDescription.trim();
      if (relBroadcastId) payload.evidence_broadcast_id = relBroadcastId;
      if (relSourceId) payload.source_id = relSourceId;
      await api(`/api/v1/entities/${id}/relationships`, { method: 'POST', body: JSON.stringify(payload) });
      setInfo('Evidence-backed relationship recorded. It is labelled manual-v1 and kept separate from auto-extracted co-mentions.');
      setRelTarget('');
      setRelDescription('');
      setRelBroadcastId('');
      setRelSourceId('');
      setRelVerification('source_reported');
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to record relationship.');
    } finally {
      setBusy(null);
    }
  }

  if (loading) return <div className="loading">Loading entity profile...</div>;
  if (error && !entity) return <div className="alert error">{error}</div>;
  if (!entity) return null;

  const isPerson = entity.entity_type === 'person';
  const targetOptions = allEntities.filter((row) => row.id !== entity.id);

  return (
    <div className="page">
      <Link to="/entities" className="back-link">&larr; Back to entities</Link>
      <header className="page-head">
        <div>
          <p className="eyebrow">{entity.entity_type} profile</p>
          <h1>{entity.canonical_name}</h1>
          {entity.name_ar && <p className="arabic" lang="ar" dir="rtl">{entity.name_ar}</p>}
          {entity.name_fr && <p className="muted">{entity.name_fr}</p>}
          {entity.description && <p className="muted">{entity.description}</p>}
          {entity.website_url && (
            <p className="fine-print"><a href={entity.website_url} target="_blank" rel="noreferrer noopener">{entity.website_url}</a></p>
          )}
        </div>
        <div className="chips">
          <span className={`badge verification-${entity.verification_status}`}>{entity.verification_status}</span>
          {entity.country_code && <span className="chip">{entity.country_code}</span>}
        </div>
      </header>

      {error && <div className="alert error">{error}</div>}
      {info && <div className="alert success">{info}</div>}

      <section className="two-col">
        <div className="stack">
          <article className="panel stack">
            <div className="panel-head">
              <h2>Gazetteer mentions</h2>
              <span className="badge">auto-extracted</span>
            </div>
            {entity.mentions.length === 0 ? (
              <div className="empty">No accessible transcript mentions for this entity. No mention is fabricated.</div>
            ) : (
              <ul className="evidence-list">
                {entity.mentions.map((mention, index) => (
                  <li key={`${mention.broadcast_id}-${mention.segment_id}-${index}`}>
                    <Link to={`/broadcasts/${mention.broadcast_id}${mention.segment_id ? `#segment-${mention.segment_id}` : ''}`}>
                      {mention.broadcast_title}
                    </Link>
                    <span className="badge">{mention.visibility}</span>
                    {mention.surface_text && <span className="fine-print">surface: {mention.surface_text}</span>}
                    <span className="badge">{mention.verification_status}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="fine-print">Mentions are deterministic gazetteer matches from the transcript; they do not assert identity or expertise.</p>
          </article>

          <article className="panel stack">
            <div className="panel-head">
              <h2>Topics covered alongside this entity</h2>
              <span className="badge">deterministic</span>
            </div>
            {entity.topics.length === 0 ? <p className="muted">No topics linked through accessible mentions.</p> : (
              <div className="chips">
                {entity.topics.map((topic) => (
                  <Link key={topic.id} to={`/archive?topic=${topic.slug}`} className="chip">
                    {topic.name_en} ({topic.broadcast_count})
                  </Link>
                ))}
              </div>
            )}
          </article>

          <article className="panel stack">
            <div className="panel-head">
              <h2>Co-mentioned entities</h2>
              <span className="badge">auto-extracted</span>
            </div>
            <p className="fine-print">{CO_MENTION_NOTE} Method: <span className="mono">{entity.co_mention_method}</span>.</p>
            {entity.co_mentioned_entities.length === 0 ? <p className="muted">No co-mentions in accessible broadcasts.</p> : (
              <ul className="evidence-list">
                {entity.co_mentioned_entities.map((other) => (
                  <li key={other.id}>
                    <Link to={`/entities/${other.id}`}>{other.canonical_name}</Link>
                    <span className="badge">{other.entity_type}</span>
                    <span className="fine-print">{other.shared_broadcasts} shared broadcast{other.shared_broadcasts === 1 ? '' : 's'} · {other.co_mentions} co-mention{other.co_mentions === 1 ? '' : 's'}</span>
                    <span className="badge">{other.verification_status}</span>
                  </li>
                ))}
              </ul>
            )}
          </article>
        </div>

        <div className="stack">
          {isPerson && (
            <article className="panel stack">
              <div className="panel-head">
                <h2>Verified expertise</h2>
                <span className="badge verified">evidence required</span>
              </div>
              <p className="fine-print">{EXPERTISE_RULE}</p>
              {entity.expertise.length === 0 ? <p className="muted">No verified expertise recorded.</p> : (
                <ul className="evidence-list">
                  {entity.expertise.map((item) => (
                    <li key={item.id}>
                      <span className="chip">{item.topic ? item.topic.name_en : item.keyword}</span>
                      {item.topic && item.keyword && <span className="fine-print">keyword: {item.keyword}</span>}
                      <span className={`badge ${item.evidence.type === 'public_source' ? 'status-source' : 'verified'}`}>
                        {item.evidence.type === 'public_source' ? 'public source' : 'interview segment'}
                      </span>
                      {item.evidence.type === 'interview_segment' && item.evidence.broadcast_id && (
                        <Link to={`/broadcasts/${item.evidence.broadcast_id}${item.evidence.segment_id ? `#segment-${item.evidence.segment_id}` : ''}`}>
                          {item.evidence.broadcast_title || 'Interview broadcast'}
                          {typeof item.evidence.segment_start_ms === 'number' ? ` @ ${formatTime(item.evidence.segment_start_ms)}` : ''}
                        </Link>
                      )}
                      {item.evidence.type === 'public_source' && (
                        item.evidence.source_url
                          ? <a href={item.evidence.source_url} target="_blank" rel="noreferrer noopener">{item.evidence.source_name || 'Public source'}</a>
                          : <span>{item.evidence.source_name || 'Public source'}</span>
                      )}
                      <span className="badge verified">{item.verification_status}</span>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          )}

          <article className="panel stack">
            <div className="panel-head">
              <h2>Evidence-backed relationships</h2>
              <span className="badge">curated</span>
            </div>
            {entity.relationships.length === 0 ? (
              <p className="muted">No curated relationships recorded. Co-mentions above are not relationships.</p>
            ) : (
              <ul className="evidence-list">
                {entity.relationships.map((rel) => {
                  const other = rel.direction === 'outgoing' ? rel.target_entity : rel.direction === 'incoming' ? rel.source_entity : rel.target_entity;
                  const otherId = other?.id || (rel.direction === 'incoming' ? rel.source_entity?.id : rel.target_entity?.id);
                  return (
                    <li key={rel.id}>
                      <span className="chip">{rel.relationship_type.replace(/_/g, ' ')}</span>
                      <span className="badge">{rel.direction || 'link'}</span>
                      {otherId && other && <Link to={`/entities/${otherId}`}>{other.canonical_name}</Link>}
                      <span className="badge">{rel.verification_status}</span>
                      <span className="fine-print">method <span className="mono">{rel.method}</span></span>
                      {rel.description && <span className="evidence-note">{rel.description}</span>}
                      {rel.evidence_broadcast_id && (
                        <Link to={`/broadcasts/${rel.evidence_broadcast_id}${rel.evidence_segment_id ? `#segment-${rel.evidence_segment_id}` : ''}`}>
                          evidence broadcast: {rel.evidence_broadcast_title || rel.evidence_broadcast_id.slice(0, 8)}
                        </Link>
                      )}
                      {rel.source_id && <span className="fine-print">source: {rel.source_name || rel.source_id}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
          </article>

          <article className="panel stack">
            <div className="panel-head">
              <h2>Collaborations</h2>
              <Link to="/collaborations">All collaborations &rarr;</Link>
            </div>
            {entity.collaborations.length === 0 ? <p className="muted">No confirmed collaboration records reference this entity.</p> : (
              <ul className="evidence-list">
                {entity.collaborations.map((collab) => (
                  <li key={collab.id}>
                    <Link to="/collaborations">{collab.title}</Link>
                    <span className="badge">{collab.status}</span>
                    <span className="badge">{collab.verification_status}</span>
                    <span className="fine-print">{collab.station?.name || 'Unknown station'}</span>
                  </li>
                ))}
              </ul>
            )}
          </article>

          <article className="panel stack">
            <div className="panel-head">
              <h2>Rule-based recommendations</h2>
              <Link to="/recommendations">All recommendations &rarr;</Link>
            </div>
            {entity.recommendations.length === 0 ? <p className="muted">No accessible recommendations involve this entity.</p> : (
              <ul className="evidence-list">
                {entity.recommendations.map((rec) => (
                  <li key={rec.id}>
                    <span className={`badge status-recommendation-${rec.status}`}>{rec.status}</span>
                    <span>{rec.title}</span>
                    <span className="fine-print">score {rec.score.toFixed(2)}</span>
                    <span className="fine-print">{rec.rationale}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="fine-print">{EVIDENCE_DISCLAIMER}</p>
          </article>
        </div>
      </section>

      {canCurate && (
        <section className="panel stack">
          <div className="panel-head">
            <h2>Curation controls</h2>
            <span className="badge">researcher / admin</span>
          </div>
          <p className="fine-print">
            Curators record only evidence-backed facts. Interview expertise requires the person to already be recorded as a guest, interviewee or expert
            participant on the broadcast; add participants from the broadcast page first. Incidental mentions are rejected.
          </p>
          <div className="two-col">
            {isPerson && (
              <form className="stack" onSubmit={addExpertise}>
                <h3>Record verified expertise</h3>
                <div className="form-row">
                  <label>Topic
                    <select value={exTopic} onChange={(e) => setExTopic(e.target.value)}>
                      <option value="">No topic (keyword only)</option>
                      {topics.map((t) => <option key={t.slug} value={t.slug}>{t.name_en}</option>)}
                    </select>
                  </label>
                  <label>Keyword (optional)
                    <input value={exKeyword} onChange={(e) => setExKeyword(e.target.value)} maxLength={160} placeholder="e.g. economie numerique" />
                  </label>
                </div>
                <label>Evidence kind
                  <select value={exMode} onChange={(e) => setExMode(e.target.value as 'public_source' | 'interview')}>
                    <option value="public_source">Registered public professional source</option>
                    <option value="interview">Interview / guest segment on a broadcast</option>
                  </select>
                </label>
                {exMode === 'public_source' ? (
                  <label>Public source
                    <select value={exSourceId} onChange={(e) => setExSourceId(e.target.value)}>
                      <option value="">Select source...</option>
                      {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                    </select>
                  </label>
                ) : (
                  <>
                    <label>Interview broadcast
                      <select value={exBroadcastId} onChange={(e) => loadSegments(e.target.value)}>
                        <option value="">Select broadcast...</option>
                        {broadcasts.map((b) => <option key={b.id} value={b.id}>{b.title} ({b.visibility})</option>)}
                      </select>
                    </label>
                    <label>Supporting transcript segment
                      <select value={exSegmentId} onChange={(e) => setExSegmentId(e.target.value)} disabled={!exSegments.length}>
                        <option value="">{exSegments.length ? 'Select segment...' : 'No transcript segments available'}</option>
                        {exSegments.map((seg) => (
                          <option key={seg.id} value={seg.id}>[{formatTime(seg.start_ms)}] {seg.text.slice(0, 70)}</option>
                        ))}
                      </select>
                    </label>
                  </>
                )}
                <button className="button primary" type="submit" disabled={busy === 'expertise'}>
                  {busy === 'expertise' ? 'Saving...' : 'Add expertise'}
                </button>
              </form>
            )}

            <form className="stack" onSubmit={addRelationship}>
              <h3>Record evidence-backed relationship</h3>
              <div className="form-row">
                <label>Target entity
                  <select value={relTarget} onChange={(e) => setRelTarget(e.target.value)}>
                    <option value="">Select entity...</option>
                    {targetOptions.map((row) => <option key={row.id} value={row.id}>{row.canonical_name} ({row.entity_type})</option>)}
                  </select>
                </label>
                <label>Relationship type
                  <select value={relType} onChange={(e) => setRelType(e.target.value)}>
                    {REL_TYPES.map((type) => <option key={type} value={type}>{type.replace(/_/g, ' ')}</option>)}
                  </select>
                </label>
              </div>
              <label>Description
                <input value={relDescription} onChange={(e) => setRelDescription(e.target.value)} maxLength={1000} placeholder="What does the evidence say?" />
              </label>
              <div className="form-row">
                <label>Evidence broadcast (optional)
                  <select value={relBroadcastId} onChange={(e) => setRelBroadcastId(e.target.value)}>
                    <option value="">No broadcast</option>
                    {broadcasts.map((b) => <option key={b.id} value={b.id}>{b.title} ({b.visibility})</option>)}
                  </select>
                </label>
                <label>Registered source (optional)
                  <select value={relSourceId} onChange={(e) => setRelSourceId(e.target.value)}>
                    <option value="">No source</option>
                    {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                </label>
              </div>
              <label>Verification status
                <select value={relVerification} onChange={(e) => setRelVerification(e.target.value)}>
                  {VERIFICATION.map((v) => <option key={v} value={v}>{v}</option>)}
                </select>
              </label>
              <p className="fine-print">At least one evidence link (broadcast or registered source) is required; curated records are method <span className="mono">manual-v1</span>.</p>
              <button className="button primary" type="submit" disabled={busy === 'relationship'}>
                {busy === 'relationship' ? 'Saving...' : 'Add relationship'}
              </button>
            </form>
          </div>
        </section>
      )}
    </div>
  );
}
