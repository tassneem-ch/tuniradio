import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, ApiError } from '../api';
import type { GraphData, GraphEdge, GraphNode, User } from '../types';

const EDGE_TYPES = [
  { value: '', label: 'All edge types' },
  { value: 'topic_coverage', label: 'Station topic coverage (auto)' },
  { value: 'entity_mention', label: 'Entity mentions (auto)' },
  { value: 'entity_relationship', label: 'Curated relationships' },
  { value: 'recommendation', label: 'Rule-based recommendations' },
  { value: 'collaboration', label: 'Recorded collaborations' },
];

export default function GraphPage({ user }: { user: User }) {
  const canReview = user.role === 'admin' || user.role === 'researcher';
  const [data, setData] = useState<GraphData | null>(null);
  const [includeDismissed, setIncludeDismissed] = useState(false);
  const [edgeType, setEdgeType] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    const params = new URLSearchParams();
    if (includeDismissed) params.set('include_dismissed', 'true');
    api<GraphData>(`/api/v1/graph?${params.toString()}`)
      .then(setData)
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Unable to load graph data.'))
      .finally(() => setLoading(false));
  }, [includeDismissed]);

  const nodesById = useMemo(() => {
    const map: Record<string, GraphNode> = {};
    for (const node of data?.nodes || []) map[node.id] = node;
    return map;
  }, [data]);

  const nodesByType = useMemo(() => {
    const groups: Record<string, GraphNode[]> = {};
    for (const node of data?.nodes || []) (groups[node.type] ||= []).push(node);
    return groups;
  }, [data]);

  const edges = useMemo<GraphEdge[]>(
    () => (data?.edges || []).filter((edge) => !edgeType || edge.type === edgeType),
    [data, edgeType],
  );

  function nodeLabel(nodeId: string): string {
    return nodesById[nodeId]?.label || nodeId;
  }

  function nodeLink(nodeId: string): JSX.Element {
    const node = nodesById[nodeId];
    if (!node) return <span className="mono">{nodeId}</span>;
    if (node.type === 'entity') return <Link to={`/entities/${nodeId.replace(/^entity:/, '')}`}>{node.label}</Link>;
    if (node.type === 'station' && typeof node.station_slug === 'string') {
      return <Link to={`/stations?station=${encodeURIComponent(node.station_slug)}`}>{node.label}</Link>;
    }
    if (node.type === 'topic' && typeof node.slug === 'string') {
      return <Link to={`/archive?topic=${encodeURIComponent(node.slug)}`}>{node.label}</Link>;
    }
    return <span>{node.label}</span>;
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Phase 6 - Ecosystem</p>
          <h1>Relationship graph data</h1>
          <p className="muted">
            A read-only, list-based view of the graph data API (no graph database). Edges stay separated by type, method and verification status so
            auto-extracted links, curated relationships, unconfirmed suggestions and recorded collaborations are never confused.
          </p>
        </div>
        {data && <span className="pill"><span className="mono">{data.method}</span></span>}
      </header>

      <p className="fine-print">
        Only nodes and edges derived from broadcasts you can access are returned. Topic coverage and entity mentions are deterministic auto-extractions;
        relationships are curated with evidence; recommendations are unconfirmed suggestions; collaborations are recorded records.
      </p>

      {error && <div className="alert error">{error}</div>}

      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        <select value={edgeType} onChange={(e) => setEdgeType(e.target.value)} aria-label="Filter edges by type">
          {EDGE_TYPES.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        {canReview && (
          <label className="checkbox-label" style={{ alignItems: 'center' }}>
            <input type="checkbox" checked={includeDismissed} onChange={(e) => setIncludeDismissed(e.target.checked)} />
            Include dismissed recommendations
          </label>
        )}
      </form>

      {loading ? <div className="loading">Loading graph data...</div> : data && (
        <>
          {data.note && <div className="alert note">{data.note}</div>}

          <section className="panel stack">
            <div className="panel-head">
              <h2>Nodes</h2>
              <span className="pill">{data.nodes.length} node{data.nodes.length === 1 ? '' : 's'}</span>
            </div>
            {data.nodes.length === 0 ? <div className="empty">No nodes yet. Process public broadcasts or curate entities and relationships to populate the graph.</div> : (
              Object.entries(nodesByType).map(([type, nodes]) => (
                <div key={type}>
                  <h3>{type} <span className="fine-print">({nodes.length})</span></h3>
                  <div className="chips">
                    {nodes.map((node) => (
                      <span key={node.id} className="chip">
                        {nodeLink(node.id)}
                        {typeof node.verification_status === 'string' && node.verification_status !== 'auto_extracted' && (
                          <span className="fine-print"> · {node.verification_status}</span>
                        )}
                        {node.verification_status === 'auto_extracted' && <span className="fine-print"> · auto-extracted</span>}
                      </span>
                    ))}
                  </div>
                </div>
              ))
            )}
          </section>

          <section className="panel stack">
            <div className="panel-head">
              <h2>Edges</h2>
              <span className="pill">{edges.length} edge{edges.length === 1 ? '' : 's'}</span>
            </div>
            {edges.length === 0 ? <div className="empty">No edges for this filter.</div> : (
              <div className="table-wrap" style={{ boxShadow: 'none', border: '1px solid var(--line)' }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Type</th>
                      <th>Source</th>
                      <th>Target</th>
                      <th>Label</th>
                      <th>Method</th>
                      <th>Status / verification</th>
                    </tr>
                  </thead>
                  <tbody>
                    {edges.map((edge) => (
                      <tr key={`${edge.type}-${edge.source}-${edge.target}-${edge.id || edge.label}`}>
                        <td><span className="badge">{edge.type.replace(/_/g, ' ')}</span></td>
                        <td>{nodeLink(edge.source)}</td>
                        <td>{nodeLink(edge.target)}</td>
                        <td>{edge.label || `${nodeLabel(edge.source)} -> ${nodeLabel(edge.target)}`}</td>
                        <td>{edge.method ? <span className="mono">{edge.method}</span> : <span className="muted">-</span>}</td>
                        <td>
                          {edge.status && <span className="badge">{edge.status}</span>}
                          {edge.verification_status && edge.verification_status !== edge.status && (
                            <span className="badge">{edge.verification_status}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
