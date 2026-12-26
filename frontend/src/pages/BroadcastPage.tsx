import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, ApiError, formatBytes, formatDuration, formatTime } from '../api';
import type { Broadcast } from '../types';

export default function BroadcastPage() {
  const { id } = useParams();
  const [broadcast, setBroadcast] = useState<Broadcast | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    api<Broadcast>(`/api/v1/broadcasts/${id}`)
      .then(async (data) => {
        setBroadcast(data);
        if (data.audio?.id) {
          try {
            const ticket = await api<{ url: string }>(`/api/v1/audio/${data.audio.id}/download-url`);
            setAudioUrl(ticket.url);
          } catch {
            setAudioUrl(null);
          }
        }
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Unable to load broadcast.'))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) return <div className="loading">Loading broadcast…</div>;
  if (error) return <div className="alert error">{error}</div>;
  if (!broadcast) return null;

  const segments = broadcast.segments || [];
  return (
    <div className="page">
      <Link to="/archive" className="back-link">← Back to archive</Link>
      <header className="page-head">
        <div>
          <p className="eyebrow">{broadcast.station_name || 'Unknown station'} · {broadcast.visibility}</p>
          <h1>{broadcast.title}</h1>
          {broadcast.description && <p className="muted">{broadcast.description}</p>}
        </div>
        <span className={`badge ${broadcast.has_transcript ? 'verified' : 'status-queued'}`}>{broadcast.has_transcript ? 'transcribed' : 'no transcript'}</span>
      </header>

      <section className="two-col">
        <article className="panel stack">
          <h2>Recording</h2>
          <dl className="facts">
            <div><dt>Broadcast date</dt><dd>{broadcast.broadcast_date || 'Not specified'}</dd></div>
            <div><dt>Duration</dt><dd>{formatDuration(broadcast.duration_ms)}</dd></div>
            <div><dt>Language</dt><dd>{broadcast.language_code || 'Unspecified'}</dd></div>
            <div><dt>Original file</dt><dd>{broadcast.audio ? `${broadcast.audio.original_filename} · ${formatBytes(broadcast.audio.size_bytes)}` : 'Unavailable'}</dd></div>
          </dl>
          {audioUrl ? (
            <audio controls src={audioUrl} className="audio-player" />
          ) : (
            <div className="empty">Audio playback is unavailable or you do not have access.</div>
          )}
          {broadcast.source_note && <p className="fine-print">Source note: {broadcast.source_note}</p>}
          <div className="coming-soon">
            <h3>Method note</h3>
            <p>Topics, entities and summaries are deterministic auto-extractions from the transcript; they are not verified facts or generative-AI output. Check the transcript and original audio before quoting.</p>
          </div>
        </article>

        <article className="panel stack">
          <h2>Transcript</h2>
          {!broadcast.has_transcript ? (
            <div className="empty">No transcript is available yet. Check the processing job status.</div>
          ) : segments.length === 0 ? (
            <p>{broadcast.full_text}</p>
          ) : (
            <ol className="transcript-list">
              {segments.map((segment) => (
                <li key={segment.id} id={`segment-${segment.id}`}>
                  <button
                    type="button"
                    className="timestamp"
                    onClick={() => {
                      const el = document.querySelector<HTMLAudioElement>('.audio-player');
                      if (el) { el.currentTime = segment.start_ms / 1000; el.play().catch(() => undefined); }
                    }}
                    title="Jump to this point"
                  >
                    {formatTime(segment.start_ms)}
                  </button>
                  <p>{segment.text}</p>
                </li>
              ))}
            </ol>
          )}
          <p className="fine-print">Transcripts are automatic and may contain errors, especially names, numbers and code-switched phrases. Keep the original audio for verification.</p>
        </article>
      </section>

      {broadcast.analysis && (
        <section className="panel stack">
          <div className="panel-head">
            <h2>Broadcast analysis</h2>
            <span className="badge">auto-extracted</span>
          </div>
          <div>
            <h3>Topics</h3>
            <div className="chips">
              {broadcast.analysis.topics.length === 0 ? <span className="muted">No topics detected.</span> : broadcast.analysis.topics.map((t) => (
                <span key={t.id} className="chip">
                  {t.name_en}{t.score > 0 ? ` · ${t.score}` : ''}
                  {(t.evidence_segment_ids || []).slice(0, 3).map((sid, index) => (
                    <a key={sid} href={`#segment-${sid}`} className="evidence-link" title="Jump to supporting transcript segment">{index + 1}</a>
                  ))}
                </span>
              ))}
            </div>
          </div>
          {broadcast.analysis.summaries.map((summary) => (
            <div key={summary.type}>
              <h3>{summary.type === 'short' ? 'Short summary' : summary.type === 'detailed' ? 'Detailed summary' : 'Key points'} <span className="fine-print">· {summary.method} · extractive</span></h3>
              {summary.content.text && <p>{summary.content.text}</p>}
              {summary.content.points && (
                <ul className="key-points">
                  {summary.content.points.map((point, index) => <li key={index}>{point.text}</li>)}
                </ul>
              )}
            </div>
          ))}
          <div>
            <h3>Keywords</h3>
            <div className="chips">
              {broadcast.analysis.keywords.length === 0 ? <span className="muted">No keywords extracted.</span> : broadcast.analysis.keywords.map((k) => (
                <span key={k.keyword} className="chip muted-chip">{k.keyword}</span>
              ))}
            </div>
          </div>
          <div>
            <h3>Entities</h3>
            {broadcast.analysis.entities.length === 0 ? <p className="muted">No gazetteer entities were mentioned in this transcript.</p> : (
              <ul className="entity-list">
                {broadcast.analysis.entities.map((entity) => (
                  <li key={entity.id}>
                    <strong>{entity.canonical_name}</strong> <span className="fine-print">{entity.entity_type} · {entity.mention_count} mention{entity.mention_count === 1 ? '' : 's'} · {entity.verification_status}</span>
                    {entity.segments.slice(0, 5).map((sid, index) => (
                      <a key={sid} href={`#segment-${sid}`} className="evidence-link" title="Jump to supporting transcript segment">{index + 1}</a>
                    ))}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <h3>Language mix <span className="fine-print">· script estimate</span></h3>
            <div className="chips">
              {broadcast.analysis.languages.map((l) => (
                <span key={l.language_code} className="chip">{l.language_code} · {Math.round(l.share * 100)}%</span>
              ))}
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
