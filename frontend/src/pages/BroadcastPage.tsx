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
            <h3>Analysis</h3>
            <p>Topics, named entities, keywords and summaries are added in Phase 5. This page currently shows only the transcript and recording metadata.</p>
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
                <li key={segment.id}>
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
    </div>
  );
}
