import { FormEvent, useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api';
import type { Recommendation, User } from '../types';
import { EVIDENCE_DISCLAIMER } from '../types';

const STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  { value: 'suggested', label: 'Suggested' },
  { value: 'reviewed', label: 'Reviewed' },
  { value: 'accepted', label: 'Accepted' },
  { value: 'dismissed', label: 'Dismissed' },
];

const TYPE_OPTIONS = [
  { value: '', label: 'All types' },
  { value: 'station_org', label: 'Station - organisation' },
  { value: 'station_station', label: 'Station - station' },
  { value: 'expert_station', label: 'Expert - station' },
  { value: 'brand_station', label: 'Brand - station' },
];

const TYPE_LABELS: Record<string, string> = {
  station_org: 'Station and organisation',
  station_station: 'Station and station',
  expert_station: 'Expert and station',
  brand_station: 'Brand and station',
};

function reviewActions(status: string): { target: string; label: string }[] {
  if (status === 'suggested') return [
    { target: 'reviewed', label: 'Mark reviewed' },
    { target: 'accepted', label: 'Accept suggestion' },
    { target: 'dismissed', label: 'Dismiss' },
  ];
  if (status === 'reviewed') return [
    { target: 'accepted', label: 'Accept suggestion' },
    { target: 'dismissed', label: 'Dismiss' },
    { target: 'suggested', label: 'Reset to suggested' },
  ];
  if (status === 'accepted') return [{ target: 'reviewed', label: 'Reopen as reviewed' }];
  if (status === 'dismissed') return [{ target: 'reviewed', label: 'Reopen as reviewed' }];
  return [];
}

export default function RecommendationsPage({ user }: { user: User }) {
  const canReview = user.role === 'admin' || user.role === 'researcher';
  const [rows, setRows] = useState<Recommendation[]>([]);
  const [status, setStatus] = useState('');
  const [type, setType] = useState('');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const load = useCallback(async (nextStatus = status, nextType = type) => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (nextStatus) params.set('status', nextStatus);
      if (nextType) params.set('type', nextType);
      const data = await api<Recommendation[]>(`/api/v1/recommendations?${params.toString()}`);
      setRows(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load recommendations.');
    } finally {
      setLoading(false);
    }
  }, [status, type]);

  useEffect(() => { load('', ''); }, []);

  function applyFilters(event: FormEvent) {
    event.preventDefault();
    load(status, type);
  }

  async function generate() {
    setBusy('generate');
    setError(null);
    setInfo(null);
    try {
      const result = await api<{ created: number; updated: number; removed: number; skipped_reviewed: number; generated: number }>(
        '/api/v1/recommendations/generate',
        { method: 'POST' },
      );
      setInfo(
        `Generated ${result.generated} rule-based suggestion(s): ${result.created} new, ${result.updated} refreshed, ${result.removed} removed, ${result.skipped_reviewed} reviewed suggestion(s) left untouched.`,
      );
      await load(status, type);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to generate recommendations.');
    } finally {
      setBusy(null);
    }
  }

  async function review(id: string, target: string) {
    setBusy(id);
    setError(null);
    setInfo(null);
    try {
      const note = notes[id]?.trim();
      const updated = await api<Recommendation>(`/api/v1/recommendations/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ status: target, review_note: note ? note : undefined }),
      });
      setRows((current) => current.map((row) => (row.id === id ? updated : row)).filter((row) => !status || row.status === status));
      setNotes((current) => ({ ...current, [id]: '' }));
      setInfo('Review status updated. No collaboration record was created; confirmed collaborations are saved separately.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to update review status.');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Phase 6 - Ecosystem</p>
          <h1>Collaboration recommendations</h1>
          <p className="muted">
            Deterministic, rule-based suggestions with score breakdowns and evidence. Recommendations are suggestions only
            and never form a confirmed partnership. <Link to="/collaborations">Confirmed collaborations</Link> are stored separately.
          </p>
        </div>
        {canReview && (
          <button className="button primary" type="button" onClick={generate} disabled={busy === 'generate'}>
            {busy === 'generate' ? 'Generating...' : 'Generate recommendations'}
          </button>
        )}
      </header>

      <div className="alert note">{EVIDENCE_DISCLAIMER}</div>
      {!canReview && (
        <p className="fine-print">Review and generation actions are restricted to researchers and admins. You are viewing the read-only list.</p>
      )}
      {error && <div className="alert error">{error}</div>}
      {info && <div className="alert success">{info}</div>}

      <form className="filters" onSubmit={applyFilters}>
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by review status">
          {STATUS_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Filter by recommendation type">
          {TYPE_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        <button className="button" type="submit">Apply filters</button>
      </form>

      {loading ? <div className="loading">Loading recommendations...</div> : rows.length === 0 ? (
        <div className="empty">
          No rule-based recommendations are stored for this filter. Suggestions appear only when public broadcast evidence meets the deterministic
          thresholds (mentions, shared topics, or verified expertise). Nothing is fabricated when evidence is missing.
        </div>
      ) : (
        <section className="card-list">
          {rows.map((row) => (
            <article className="panel rec-card" key={row.id}>
              <div className="panel-head">
                <div>
                  <span className={`badge status-recommendation-${row.status}`}>{row.status}</span>{' '}
                  <span className="badge">{TYPE_LABELS[row.recommendation_type] || row.recommendation_type}</span>
                  <h2>{row.title}</h2>
                </div>
                <div className="score-pill" title="Deterministic rule-based score">
                  Score <strong>{row.score.toFixed(2)}</strong>
                </div>
              </div>

              <p className="relationship-line">
                {row.recommendation_type === 'station_org' && (
                  <>{row.source_station?.name} <span className="arrow">-&gt;</span> {row.target_entity?.canonical_name}</>
                )}
                {row.recommendation_type === 'station_station' && (
                  <>{row.source_station?.name} <span className="arrow">&lt;-&gt;</span> {row.target_station?.name}</>
                )}
                {(row.recommendation_type === 'expert_station' || row.recommendation_type === 'brand_station') && (
                  <>{row.target_entity?.canonical_name} <span className="arrow">&lt;-&gt;</span> {row.target_station?.name}</>
                )}
              </p>

              <p>{row.rationale}</p>

              <details open>
                <summary>Score breakdown <span className="fine-print">weights are fixed rules; components always sum to the total</span></summary>
                <div className="breakdown-grid">
                  <div>
                    <h4>Weights</h4>
                    <dl className="facts compact">
                      {Object.entries(row.score_breakdown.weights || {}).map(([key, value]) => (
                        <div key={key}><dt>{key.replace(/_/g, ' ')}</dt><dd>{value}</dd></div>
                      ))}
                    </dl>
                  </div>
                  <div>
                    <h4>Components</h4>
                    <dl className="facts compact">
                      {Object.entries(row.score_breakdown.components || {}).map(([key, value]) => (
                        <div key={key}><dt>{key.replace(/_/g, ' ')}</dt><dd>{value}</dd></div>
                      ))}
                      <div><dt>total</dt><dd>{String(row.score_breakdown.total ?? row.score)}</dd></div>
                    </dl>
                  </div>
                </div>
                {!!row.score_breakdown.topic_labels?.length && (
                  <p className="fine-print">Matched topics: {row.score_breakdown.topic_labels.join(', ')}</p>
                )}
                {!!row.score_breakdown.shared_topics?.length && (
                  <p className="fine-print">
                    Shared topics: {row.score_breakdown.shared_topics.map((t) => `${t.name_en} (${t.slug})`).join(', ')}
                  </p>
                )}
                {!!row.score_breakdown.expertise?.length && (
                  <p className="fine-print">
                    Verified expertise: {row.score_breakdown.expertise.map((item) => item.topic || item.keyword).filter(Boolean).join(', ')}
                  </p>
                )}
              </details>

              <div>
                <h3>Evidence <span className="fine-print">deterministic auto-extractions from accessible broadcasts</span></h3>
                <ul className="evidence-list">
                  {row.evidence.map((ev) => (
                    <li key={ev.id}>
                      <span className="chip">{ev.evidence_type}</span>
                      <span className="fine-print">weight {ev.weight}</span>
                      {ev.broadcast_id && (
                        <Link to={`/broadcasts/${ev.broadcast_id}`}>
                          {ev.broadcast_title || `Broadcast ${ev.broadcast_id.slice(0, 8)}`}
                        </Link>
                      )}
                      {ev.note && <span className="evidence-note">{ev.note}</span>}
                    </li>
                  ))}
                </ul>
              </div>

              <div className="rec-meta">
                <span className="fine-print">Algorithm: <span className="mono">{row.algorithm_version}</span></span>
                {row.generated_at && <span className="fine-print">Generated: {new Date(row.generated_at).toLocaleString()}</span>}
                {row.review_note && <span className="fine-print">Review note: {row.review_note}</span>}
              </div>

              <p className="fine-print">{row.disclaimer || EVIDENCE_DISCLAIMER}</p>

              {canReview && (
                <div className="review-box">
                  <label htmlFor={`note-${row.id}`}>Review note (optional)</label>
                  <input
                    id={`note-${row.id}`}
                    value={notes[row.id] || ''}
                    onChange={(e) => setNotes((current) => ({ ...current, [row.id]: e.target.value }))}
                    placeholder="Why are you accepting, dismissing or reviewing this suggestion?"
                    maxLength={1000}
                  />
                  <div className="button-row">
                    {reviewActions(row.status).map((action) => (
                      <button
                        key={action.target}
                        type="button"
                        className={`button small${action.target === 'accepted' ? ' primary' : ''}`}
                        disabled={busy === row.id}
                        onClick={() => review(row.id, action.target)}
                      >
                        {action.label}
                      </button>
                    ))}
                  </div>
                  <p className="fine-print">Accepting only updates this suggestion's review status. It never creates a confirmed collaboration.</p>
                </div>
              )}
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
