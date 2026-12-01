import { Button, Empty, Input, Segmented, Select } from 'antd';
import { lazy, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { terms } from '../../../i18n/zh-CN';
import type { ElementDetailResult } from '../../../api/generated/types';
import { useSessionStore } from '../../../state/session';
import { PageLayout, PageHeader, KindTag, StatusTag } from '../../../ui';
import { ResourceState, useResource } from '../../admin/shared';
import { useRead } from '../objects/model';
import { elementHref } from '../elementHref';
import { BusinessCard } from '../ElementPage';
import { GraphCanvas, type CanvasNode, type GraphData } from './GraphCanvas';
import layout from '../../build/Build.module.css';
import styles from './Graph.module.css';

const Instances = lazy(() => import('./InstanceGraphPage'));
const copy = terms.labels;
const kinds: Record<string, string> = terms.kinds;
const statuses: Record<string, string> = terms.statuses.element;
function Inspector({ node, reader }: { node: CanvasNode; reader: boolean }) {
  const [query] = useSearchParams();
  const detail = useResource<ElementDetailResult>('/v2/elements/' + encodeURIComponent(node.id));
  return (
    <aside className={layout.stack} aria-label={copy.r5_graph_inspector}>
      <h2>{node.title}</h2>
      <div>
        <KindTag kind={node.kind} />
        <StatusTag status={node.status} />
      </div>
      {detail.error || !detail.data ? (
        <ResourceState error={detail.error} reload={detail.reload} />
      ) : (
        <BusinessCard detail={detail.data.data} />
      )}
      <Link to={elementHref(node.id, node.kind, reader)}>{copy.r5_open_element}</Link>
      {node.kind === 'data' && !reader && (
        <Link
          to={
            '/ontology/graph?' +
            new URLSearchParams({ view: 'instances', node: node.id, origin_query: query.toString() })
          }
        >
          {terms.assetRecords.graph}
        </Link>
      )}
    </aside>
  );
}
export default function GraphPage() {
  const [params] = useSearchParams();
  const role = useSessionStore((s) => s.session?.user.role);
  if (params.get('view') === 'instances' && role && !['viewer', 'analyst'].includes(role))
    return <Instances />;
  return <GraphWorkspace />;
}
function GraphWorkspace() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const session = useSessionStore((s) => s.session);
  const reader = ['viewer', 'analyst'].includes(session?.user.role ?? '');
  const mode = params.get('mode') === 'element' ? 'element' : 'business';
  const kind = params.get('kind') ?? '',
    status = params.get('status') ?? '',
    search = params.get('q') ?? '',
    focus = params.get('focus') ?? '';
  const grouped = params.get('group') === 'kind';
  const [entry, setEntry] = useState(search);
  const change = (values: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(values)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next);
  };
  const result = useRead<GraphData>('graph.view', { mode, kind, status, search, focus });
  const data = result.data;
  const selected = data?.nodes.find((n) => n.id === (data.focused || focus));
  const select = (id: string) => {
    setEntry('');
    change({ focus: id, q: '', group: '' });
  };
  const open = (id: string) => {
    const n = data?.nodes.find((v) => v.id === id);
    if (n) navigate(elementHref(n.id, n.kind, reader));
  };
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={copy.shell_graph}
          lead={copy.r5_graph_lead}
          extra={!reader && <Link to="/graph">{copy.r4bl_old_entry}</Link>}
        />
      }
    >
      <div className={layout.toolbar}>
        <Segmented
          aria-label={copy.r5_graph_view}
          value={mode}
          options={[
            { value: 'business', label: copy.r5_business_graph },
            { value: 'element', label: copy.r5_element_graph },
          ]}
          onChange={(v) => {
            setEntry('');
            change({ mode: String(v), kind: '', focus: '', q: '', group: '' });
          }}
        />
        <Input.Search
          className={layout.search}
          aria-label={copy.r5_graph_search}
          placeholder={copy.r5_graph_search}
          value={entry}
          allowClear
          onChange={(e) => setEntry(e.target.value)}
          onSearch={(v) => change({ q: v.trim(), focus: '', group: '' })}
        />
        <Select
          aria-label={copy.r5_graph_kind}
          value={kind}
          options={[
            { value: '', label: copy.r5_graph_kind },
            ...Object.entries(kinds)
              .filter(([key]) => mode === 'element' || key === 'object_type')
              .map(([value, label]) => ({ value, label })),
          ]}
          onChange={(v) => change({ kind: v, q: '', focus: '' })}
        />
        <Select
          aria-label={copy.r5_graph_status}
          value={status}
          options={[
            { value: '', label: copy.r5_graph_status },
            ...(reader ? ['published'] : ['published', 'draft', 'candidate', 'review', 'approved']).map(
              (value) => ({ value, label: statuses[value] ?? value }),
            ),
          ]}
          onChange={(v) => change({ status: v, q: '', focus: '' })}
        />
        <Button onClick={() => change({ group: grouped ? '' : 'kind' })} aria-pressed={grouped}>
          {copy.r5_graph_group}
        </Button>
      </div>
      {!data || result.error ? (
        <ResourceState error={result.error?.message} reload={() => void result.refetch()} />
      ) : (
        <>
          <p aria-live="polite">
            {copy.r5_graph_shown} {grouped ? data.total : data.nodes.length} / {copy.r5_graph_total}{' '}
            {data.total}
            {data.edge_limit ? ' · ' + copy.r5_graph_edges_limit : ''}
          </p>
          {grouped ? (
            <div className={styles.groups}>
              {Object.entries(data.groups).map(([k, n]) => (
                <Button key={k} onClick={() => change({ kind: k, group: '', q: '', focus: '' })}>
                  {kinds[k] ?? k} · {n} · {copy.r5_graph_expand}
                </Button>
              ))}
            </div>
          ) : !data.nodes.length ? (
            <Empty description={copy.r5_graph_empty} />
          ) : (
            <div className={styles.split}>
              <section className={layout.stack}>
                <GraphCanvas data={data} onSelect={select} onOpen={open} />
                <details>
                  <summary>{copy.r5_graph_nodes}</summary>
                  <ul className={styles.nodes}>
                    {data.nodes.map((n) => (
                      <li key={n.id}>
                        <Button type="link" onClick={() => select(n.id)}>
                          {n.title}
                        </Button>
                      </li>
                    ))}
                  </ul>
                </details>
              </section>
              {selected ? (
                <Inspector key={selected.id} node={selected} reader={reader} />
              ) : (
                <aside className={layout.card}>
                  <h2>{copy.r5_graph_inspector}</h2>
                  <p>{copy.r5_graph_inspect_hint}</p>
                  {data.edges.slice(0, 5).map((e) => (
                    <p key={e.id}>
                      {data.nodes.find((n) => n.id === e.source)?.title} · {e.label} ·{' '}
                      {data.nodes.find((n) => n.id === e.target)?.title}
                    </p>
                  ))}
                </aside>
              )}
            </div>
          )}
        </>
      )}
    </PageLayout>
  );
}
