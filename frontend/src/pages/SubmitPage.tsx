import { ChangeEvent, FormEvent, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError, formatBytes, formatDuration, uploadToTicket } from '../api';
import type { Job, Station } from '../types';

const EXT_BY_MIME: Record<string, string> = {
  'audio/wav': 'wav',
  'audio/x-wav': 'wav',
  'audio/wave': 'wav',
  'audio/mpeg': 'mp3',
  'audio/mp3': 'mp3',
  'audio/mp4': 'm4a',
  'audio/m4a': 'm4a',
  'audio/x-m4a': 'm4a',
  'audio/ogg': 'ogg',
  'application/ogg': 'ogg',
  'audio/webm': 'webm',
  'video/webm': 'webm',
};

interface UploadTicket {
  audio: { id: string; status: string };
  upload: { url: string; method: string; headers: Record<string, string>; expires_in: number };
}

export default function SubmitPage() {
  const [stations, setStations] = useState<Station[]>([]);
  const [stationId, setStationId] = useState('');
  const [mode, setMode] = useState<'upload' | 'record'>('upload');
  const [blob, setBlob] = useState<Blob | null>(null);
  const [filename, setFilename] = useState('recording.wav');
  const [contentType, setContentType] = useState('audio/wav');
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [broadcastDate, setBroadcastDate] = useState('');
  const [visibility, setVisibility] = useState<'private' | 'public'>('private');
  const [rights, setRights] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);

  const [recording, setRecording] = useState(false);
  const [paused, setPaused] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const streamRef = useRef<MediaStream | null>(null);

  useEffect(() => {
    api<Station[]>('/api/v1/stations?limit=100')
      .then((rows) => { setStations(rows); if (rows.length) setStationId(rows[0].id); })
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Unable to load stations.'));
  }, []);

  useEffect(() => {
    if (!recording || paused) return;
    const timer = window.setInterval(() => setElapsed((value) => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, [recording, paused]);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const next = await api<Job>(`/api/v1/jobs/${jobId}`);
        if (cancelled) return;
        setJob(next);
        if (['completed', 'failed', 'cancelled'].includes(next.status)) return;
      } catch {
        /* transient polling errors are ignored */
      }
      timer = window.setTimeout(poll, 2500);
    };
    poll();
    return () => { cancelled = true; if (timer) window.clearTimeout(timer); };
  }, [jobId]);

  useEffect(() => () => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
  }, []);

  function setAudio(nextBlob: Blob, name: string, type: string) {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setBlob(nextBlob);
    setFilename(name);
    setContentType(type);
    setPreviewUrl(URL.createObjectURL(nextBlob));
  }

  function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setMode('upload');
    const type = (file.type || 'audio/wav').toLowerCase();
    setAudio(file, file.name || `recording.${EXT_BY_MIME[type] || 'wav'}`, type);
    setError(null);
  }

  async function startRecording() {
    setError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('This browser does not support in-browser recording. Use the upload tab instead.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
      const mime = candidates.find((candidate) => MediaRecorder.isTypeSupported(candidate)) || '';
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => { if (event.data.size > 0) chunksRef.current.push(event.data); };
      recorder.onstop = () => {
        const type = (recorder.mimeType || mime || 'audio/webm').split(';')[0].toLowerCase();
        const recorded = new Blob(chunksRef.current, { type });
        if (recorded.size === 0) {
          setError('No audio was captured. Please try again.');
        } else {
          setAudio(recorded, `recorded-broadcast.${EXT_BY_MIME[type] || 'webm'}`, type);
        }
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        recorderRef.current = null;
        setRecording(false);
        setPaused(false);
      };
      recorderRef.current = recorder;
      recorder.start(1000);
      setElapsed(0);
      setRecording(true);
      setPaused(false);
    } catch {
      setError('Microphone access was denied or is unavailable.');
    }
  }

  function pauseOrResume() {
    const recorder = recorderRef.current;
    if (!recorder) return;
    if (recorder.state === 'recording') {
      recorder.pause();
      setPaused(true);
    } else if (recorder.state === 'paused') {
      recorder.resume();
      setPaused(false);
    }
  }

  function stopRecording() {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== 'inactive') recorder.stop();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!stationId || !blob) {
      setError('Choose a station and an audio file or recording first.');
      return;
    }
    if (!rights) {
      setError('Confirm that you are authorised to submit and process this recording.');
      return;
    }
    setBusy(true);
    setJob(null);
    setJobId(null);
    try {
      const ticket = await api<UploadTicket>('/api/v1/audio/uploads', {
        method: 'POST',
        body: JSON.stringify({
          filename,
          content_type: contentType,
          size_bytes: blob.size,
          station_id: stationId,
          source_type: mode === 'record' ? 'browser_recording' : 'upload',
          rights_attested: true,
          rights_notes: 'User attested authorisation at submission.',
        }),
      });
      await uploadToTicket(ticket.upload.url, ticket.upload.method, ticket.upload.headers, blob);
      await api(`/api/v1/audio/${ticket.audio.id}/complete`, { method: 'POST' });
      const idempotencyKey = typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `job-${Date.now()}-${Math.random().toString(16).slice(2)}`;
      const result = await api<{ job: Job; created: boolean }>('/api/v1/jobs', {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify({
          audio_id: ticket.audio.id,
          station_id: stationId,
          title: title.trim() || filename,
          description: description.trim() || null,
          broadcast_date: broadcastDate || null,
          visibility,
        }),
      });
      setJob(result.job);
      setJobId(result.job.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Submission failed.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Audio intake</p>
          <h1>Submit a broadcast recording</h1>
          <p className="muted">Upload an existing file or record a clip in the browser. Audio goes directly to private storage with a short-lived upload URL.</p>
        </div>
      </header>

      <div className="tabs" role="tablist">
        <button type="button" role="tab" aria-selected={mode === 'upload'} className={mode === 'upload' ? 'active' : ''} onClick={() => setMode('upload')}>Upload file</button>
        <button type="button" role="tab" aria-selected={mode === 'record'} className={mode === 'record' ? 'active' : ''} onClick={() => setMode('record')}>Record in browser</button>
      </div>

      {error && <div className="alert error" role="alert">{error}</div>}

      <form className="submit-layout" onSubmit={submit}>
        <section className="panel stack">
          <h2>1. Recording</h2>
          {mode === 'upload' ? (
            <label>
              Audio file (MP3, WAV, M4A, OGG)
              <input type="file" accept=".mp3,.wav,.m4a,.mp4,.ogg,audio/*" onChange={onFile} />
            </label>
          ) : (
            <div className="recorder">
              <div className="recorder-status">
                <span className={`record-dot ${recording ? 'live' : ''}`} />
                <strong>{recording ? (paused ? 'Paused' : 'Recording') : 'Ready to record'}</strong>
                <span className="timer">{formatDuration(elapsed * 1000)}</span>
              </div>
              <div className="button-row">
                {!recording ? (
                  <button type="button" className="button primary" onClick={startRecording}>Start recording</button>
                ) : (
                  <>
                    <button type="button" className="button" onClick={pauseOrResume}>{paused ? 'Resume' : 'Pause'}</button>
                    <button type="button" className="button danger" onClick={stopRecording}>Stop</button>
                  </>
                )}
              </div>
              <p className="fine-print">Microphone audio stays in the browser until you press Submit. Review the preview before uploading.</p>
            </div>
          )}

          {blob && previewUrl && (
            <div className="preview">
              <div className="preview-meta">
                <strong>{filename}</strong>
                <span>{formatBytes(blob.size)} · {contentType}</span>
              </div>
              <audio controls src={previewUrl} />
            </div>
          )}
        </section>

        <section className="panel stack">
          <h2>2. Broadcast metadata</h2>
          <label>
            Radio station
            <select value={stationId} onChange={(e) => setStationId(e.target.value)} required>
              {stations.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.station_type})</option>)}
            </select>
          </label>
          <label>
            Title
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Morning news bulletin" maxLength={300} />
          </label>
          <label>
            Description
            <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} placeholder="Optional context about this recording" />
          </label>
          <div className="form-row">
            <label>
              Broadcast date
              <input type="date" value={broadcastDate} onChange={(e) => setBroadcastDate(e.target.value)} />
            </label>
            <label>
              Visibility
              <select value={visibility} onChange={(e) => setVisibility(e.target.value as 'private' | 'public')}>
                <option value="private">Private</option>
                <option value="public">Public</option>
              </select>
            </label>
          </div>
          <label className="checkbox-label">
            <input type="checkbox" checked={rights} onChange={(e) => setRights(e.target.checked)} />
            <span>I confirm I am authorised to submit this recording for transcription and analysis, and I accept the retention policy.</span>
          </label>
          <button className="button primary" type="submit" disabled={busy || recording || !blob || !rights}>
            {busy ? 'Submitting…' : 'Submit for transcription'}
          </button>
          <p className="fine-print">Daily limits apply. If capacity is exhausted, the job remains queued and the UI says so; there is no paid fallback.</p>
        </section>
      </form>

      {job && (
        <section className="panel job-progress" aria-live="polite">
          <div className="panel-head">
            <h2>Processing job</h2>
            <span className={`badge status-${job.status}`}>{job.status}</span>
          </div>
          <div className="progress wide"><span style={{ width: `${job.progress_pct}%` }} /></div>
          <p className="muted">Job <span className="mono">{job.id}</span> · {job.progress_pct}% {job.blocked_reason ? `· ${job.blocked_reason}` : ''}</p>
          {job.error_message && <div className="alert error">{job.error_message}</div>}
          {job.status === 'completed' && (
            <Link className="button primary" to={`/broadcasts/${job.broadcast_id}`}>Open broadcast & transcript →</Link>
          )}
          {['queued', 'processing', 'transcribing', 'analyzing'].includes(job.status) && (
            <p className="fine-print">This page polls the job status. You can close it; the job remains in the queue and can be reviewed from Jobs.</p>
          )}
        </section>
      )}
    </div>
  );
}
