import { FormEvent, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api';
import type { Expert, Topic } from '../types';
import { EVIDENCE_DISCLAIMER, EXPERTISE_RULE } from '../types';

export default function ExpertsPage() {
  const [rows, setRows] = useState<Expert[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [q, setQ] = useState('');
  const [topic, setTopic] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load(query = q, topicSlug = topic) {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (query) params.set('q', query);
      if (topicSlug) params.set('topic', topicSlug);
      setRows(await api<Expert[]>(`/api/v1/experts?${params.toString()}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load experts.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    api<Topic[]>('/api/v1/topics').then(setTopics).catch(() => undefined);
    load('', '');
  }, []);

  function search(event: FormEvent) {
    event.preventDefault();
    load(q, topic);
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Phase 6 - Ecosystem</p>
          <h1>Experts directory</h1>
          <p className="muted">
            Verified, evidence-backed expertise only. A person appears here only after a curator records expertise backed by an interview/guest
            segment or a registered public professional source.
          </p>
        </div>
      </header>

      <div className="alert note">{EXPERTISE_RULE}</div>
      <p className="fine-print">
        No people are seeded by default. Until real interview or public-source evidence is curated, this directory stays empty. Incidental mentions
        never make a person an expert, and experts are never recommended without accessible evidence. <Link to="/entities">Open entity profiles</Link> to
        inspect curation controls.
      </p>

      <form className="filters" onSubmit={search}>
        <input placeholder="Search expert name or alias..." value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search experts" />
        <select value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Filter experts by topic">
          <option value="">All topics</option>
          {topics.map((t) => <option key={t.slug} value={t.slug}>{t.name_en}</option>)}
        </select>
        <button className="button" type="submit">Search</button>
      </form>

      {error && <div className="alert error">{error}</div>}
      {loading ? <div className="loading">Loading experts...</div> : rows.length === 0 ? (
        <div className="empty">
          No verified experts are listed. This is an honest empty state, not an error: curate a person, attach interview participation or a public
          professional source, and record verified expertise from the person's entity profile.
        </div>
      ) : (
        <section className="card-list">
          {rows.map((expert) => (
            <article className="panel stack" key={expert.id}>
              <div className="panel-head">
                <div>
                  <span className="badge verified">verified expertise</span>
                  <h2><Link to={`/entities/${expert.id}`}>{expert.canonical_name}</Link></h2>
                  {expert.name_ar && <p className="arabic" lang="ar" dir="rtl">{expert.name_ar}</p>}
                  {expert.name_fr && <p className="muted">{expert.name_fr}</p>}
                </div>
                <span className="fine-print">{expert.expertise.length} verified area{expert.expertise.length === 1 ? '' : 's'}</span>
              </div>
              {!!expert.aliases?.length && (
                <div className="chips">
                  {expert.aliases.map((a) => <span key={a.alias} className="chip muted-chip">{a.alias}</span>)}
                </div>
              )}
              <ul className="evidence-list">
                {expert.expertise.map((item) => (
                  <li key={item.id}>
                    <span className="chip">{item.topic ? item.topic.name_en : item.keyword}</span>
                    <span className={`badge ${item.evidence.type === 'public_source' ? 'status-source' : 'verified'}`}>
                      {item.evidence.type === 'public_source' ? 'public source' : 'interview segment'}
                    </span>
                    {item.evidence.type === 'interview_segment' && item.evidence.broadcast_id && (
                      <Link to={`/broadcasts/${item.evidence.broadcast_id}${item.evidence.segment_id ? `#segment-${item.evidence.segment_id}` : ''}`}>
                        {item.evidence.broadcast_title || `Broadcast ${item.evidence.broadcast_id.slice(0, 8)}`}
                      </Link>
                    )}
                    {item.evidence.type === 'public_source' && (
                      item.evidence.source_url ? (
                        <a href={item.evidence.source_url} target="_blank" rel="noreferrer noopener">{item.evidence.source_name || 'Public source'}</a>
                      ) : (
                        <span>{item.evidence.source_name || 'Public source'}</span>
                      )
                    )}
                    <span className="badge verified">{item.verification_status}</span>
                    {!item.topic && item.keyword && <span className="fine-print">keyword: {item.keyword}</span>}
                  </li>
                ))}
              </ul>
              <p className="fine-print">{EVIDENCE_DISCLAIMER}</p>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
