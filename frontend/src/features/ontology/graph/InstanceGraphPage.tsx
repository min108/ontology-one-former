import { Button, Empty } from 'antd';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { terms } from '../../../i18n/zh-CN';
import { isWorkspaceLeaving } from '../../../state/workspace-guard';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState, useResource } from '../../admin/shared';
import {
  cell,
  count,
  positive,
  RecordFilter,
  type FieldRow,
  type FieldSource,
  type InstanceDirectory,
  type InstancePageMeta,
} from '../AssetRecords';
import { GraphCanvas, type GraphData, type Viewport } from './GraphCanvas';
import layout from '../../build/Build.module.css';
import records from '../AssetRecords.module.css';
import styles from './Graph.module.css';

const c = terms.instanceGraph;
const a = terms.assetRecords;
type Level = keyof typeof c.levels;
type Item = {
  id: string;
  level: Level;
  label: string;
  href: string;
  summary?: string;
  version?: number;
  row_no?: number;
};
type Edge = { id: string; source: string; target: string; label: string; type: string };
type Source = FieldSource & { is_demo: boolean; records: number; samples: FieldRow[] };
type InstanceGraph = InstancePageMeta & {
  standard_id: string;
  title: string;
  nodes: Item[];
  edges: Edge[];
  sources: Source[];
  summary: { units: number };
  total_rows: number;
  total_mappings: number;
  source_counts: { demo: number; user: number };
  scope_note: string;
};

function project(data: InstanceGraph, source: Source) {
  const keep = new Set([data.standard_id, source.source_id]);
  let parents = [source.source_id];
  for (let depth = 0; depth < 3 && parents.length; depth++) {
    const next = data.edges
      .filter((e) => parents.includes(e.target) && !keep.has(e.source))
      .map((e) => e.source);
    next.forEach((id) => keep.add(id));
    parents = next;
  }
  for (const edge of data.edges) if (edge.source === source.source_id) keep.add(edge.target);
  const items = data.nodes.filter((n) => keep.has(n.id));
  const edges = data.edges.filter((e) => keep.has(e.source) && keep.has(e.target));
  // Center G6 nodes on the positions used by saved instance viewports.
  const coordinates = {
    organization: [118, 56],
    dataset: [438, 56],
    sheet: [758, 56],
    standard: [118, 256],
    field: [438, 256],
  };
  let rowIndex = 0;
  const graph: GraphData = {
    nodes: items.map((n) => {
      const [x, y] = n.level === 'row' ? [758, 256 + 150 * rowIndex++] : coordinates[n.level];
      const row = n.level === 'row' ? source.samples.find((r) => r.row_no === n.row_no) : undefined;
      return {
        id: n.id,
        title: [c.levels[n.level], n.label, ...(row ? [cell(row.raw_value)] : [])].join('\n'),
        kind: n.level,
        status: '',
        position: { x, y },
      };
    }),
    edges: edges.map((e) => ({ ...e, label: e.type === 'instance_value' ? a.raw : e.label })),
    focused: '',
    groups: {},
    edge_limit: false,
    total: items.length,
  };
  return { items, edges, graph };
}

const ownerKeys = ['node', 'view', 'source', 'org_id', 'dataset_id', 'instance_page'];
function savedViewport(params: URLSearchParams): Viewport | undefined {
  if (!['ivx', 'ivy', 'ivz'].every((key) => params.has(key) && params.get(key)?.trim())) return;
  const x = Number(params.get('ivx')),
    y = Number(params.get('ivy')),
    zoom = Number(params.get('ivz'));
  if ([x, y, zoom].every(Number.isFinite) && zoom >= 0.3 && zoom <= 1.6) return { x, y, zoom };
}

export default function InstanceGraphPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const path = useRef(useLocation().pathname).current;
  const mounted = useRef(false);
  const [inspected, setInspected] = useState('');
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const id = params.get('node') || '',
    org = params.get('org_id') || '',
    ledger = params.get('dataset_id') || '';
  const query = new URLSearchParams({ org_id: org, dataset_id: ledger });
  const endpoint = '/data-instances/' + encodeURIComponent(id);
  const directory = useResource<InstanceDirectory>(endpoint + '?' + query + '&page_size=1', Boolean(id));
  query.set('page', String(positive(params.get('instance_page'))));
  query.set('page_size', '10');
  const resource = useResource<InstanceGraph>(endpoint + '/graph?' + query, Boolean(id));
  const data = resource.data;
  const source = data?.sources.find((s) => s.source_id === params.get('source')) ?? data?.sources[0];
  const projection = useMemo(() => (data && source ? project(data, source) : undefined), [data, source]);
  const selected = projection?.items.find((n) => n.id === inspected);
  const change = (values: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(values)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    for (const key of ['ivx', 'ivy', 'ivz']) next.delete(key);
    setInspected('');
    setParams(next);
  };
  const save = (v: Viewport) => {
    if (!mounted.current || isWorkspaceLeaving() || window.location.pathname !== path) return;
    const current = new URLSearchParams(window.location.search);
    if (current.get('view') !== 'instances' || ownerKeys.some((k) => current.get(k) !== params.get(k)))
      return;
    current.set('ivx', v.x.toFixed(1));
    current.set('ivy', v.y.toFixed(1));
    current.set('ivz', v.zoom.toFixed(3));
    if (current.toString() !== new URLSearchParams(window.location.search).toString())
      setParams(current, { replace: true });
  };
  const back =
    params.get('origin_query') ??
    new URLSearchParams(
      path === '/graph' ? { view: 'focus', node: id } : { mode: 'element', focus: id },
    ).toString();
  const filters = directory.data?.filters;
  return (
    <PageLayout
      variant="list"
      header={<PageHeader title={c.title} extra={<Link to={path + '?' + back}>{c.back}</Link>} />}
    >
      {!id ? (
        <Empty description={c.pick}>
          <Link to="/assets?kind=data">{c.locate}</Link>
        </Empty>
      ) : !data || !filters || resource.error || directory.error ? (
        <ResourceState
          error={resource.error || directory.error}
          reload={() => {
            resource.reload();
            directory.reload();
          }}
        />
      ) : (
        <>
          <section className={layout.card} aria-label={c.standard}>
            <h2>
              <Link to={'/assets/' + encodeURIComponent(data.standard_id)}>{data.title}</Link>
            </h2>
            <dl className={records.figures}>
              {[
                [a.org, data.summary.units],
                [a.fields, data.total_mappings],
                [a.records, data.total_rows],
                [a.user, data.source_counts.user],
                [a.demo, data.source_counts.demo],
              ].map(([label, n]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{count(Number(n))}</dd>
                </div>
              ))}
            </dl>
          </section>
          <div className={layout.toolbar}>
            <RecordFilter
              label={a.org}
              accessible={c.orgFilter}
              all={a.allOrgs}
              value={org}
              options={filters.organizations}
              change={(v) => change({ org_id: v, dataset_id: '', source: '', instance_page: '' })}
            />
            <RecordFilter
              label={a.ledger}
              accessible={c.tableFilter}
              all={a.allLedgers}
              value={ledger}
              options={filters.datasets}
              change={(v) => change({ dataset_id: v, source: '', instance_page: '' })}
            />
          </div>
          {!source || !projection ? (
            <Empty description={c.noSource}>
              <Link to="/datasets">{c.intake}</Link>
            </Empty>
          ) : (
            <>
              <section className={layout.card} aria-label={c.sourceList}>
                <h2>
                  {c.sourceList} · {count(data.total)}
                </h2>
                <div className={styles.sources}>
                  {data.sources.map((s) => (
                    <Button
                      key={s.source_id}
                      aria-pressed={source.source_id === s.source_id}
                      type={source.source_id === s.source_id ? 'primary' : 'default'}
                      onClick={() => change({ source: s.source_id })}
                    >
                      {s.org_title} · {s.dataset_title} · {s.sheet} · {s.source_column} ·{' '}
                      {s.is_demo ? a.demo : a.user} · {count(s.records)} {a.row} · {a.batch} {s.batch_number}{' '}
                      · {a.mappingVersion} {s.mapping_version}
                    </Button>
                  ))}
                </div>
                <div className={layout.toolbar}>
                  <Button
                    aria-label={c.previous}
                    disabled={data.page <= 1}
                    onClick={() => change({ instance_page: String(data.page - 1), source: '' })}
                  >
                    {c.previous}
                  </Button>
                  <span>
                    {data.page} / {Math.max(1, Math.ceil(data.total / data.page_size))}
                  </span>
                  <Button
                    aria-label={c.next}
                    disabled={data.page * data.page_size >= data.total}
                    onClick={() => change({ instance_page: String(data.page + 1), source: '' })}
                  >
                    {c.next}
                  </Button>
                </div>
              </section>
              <section className={layout.card} aria-label={c.canvas}>
                <div className={layout.toolbar}>
                  <h2>
                    {source.source_column} → {data.title}
                  </h2>
                  <Link to={source.href}>{c.openLedger}</Link>
                  <Link to={source.mapping_href}>{c.openMapping}</Link>
                </div>
                <GraphCanvas
                  data={projection.graph}
                  onSelect={setInspected}
                  onOpen={(node) => {
                    const found = projection.items.find((n) => n.id === node);
                    if (found) navigate(found.href);
                  }}
                  instanceView={{ initial: savedViewport(params), save }}
                />
                {selected && (
                  <div className={layout.toolbar} aria-live="polite">
                    <strong>
                      {c.levels[selected.level]} · {selected.label}
                    </strong>
                    <span>{selected.summary}</span>
                    <Link to={selected.href}>
                      {selected.level === 'row'
                        ? c.original
                        : selected.level === 'standard'
                          ? c.openStandard
                          : c.openSource}
                    </Link>
                  </div>
                )}
                <details>
                  <summary>{c.relations}</summary>
                  <ul>
                    {projection.edges.map((e) => {
                      const from = projection.items.find((n) => n.id === e.source),
                        to = projection.items.find((n) => n.id === e.target);
                      return (
                        from &&
                        to && (
                          <li key={e.id}>
                            <Link to={from.href}>{from.label}</Link> · {e.label} →{' '}
                            <Link to={to.href}>{to.label}</Link>
                          </li>
                        )
                      );
                    })}
                  </ul>
                </details>
              </section>
              <section className={layout.card} aria-label={c.examples}>
                <h2>{c.examples}</h2>
                <p>
                  {c.shown} {source.samples.length} / {count(source.records)} {a.row}
                </p>
                <div className={records.scroll}>
                  <table className={records.table}>
                    <thead>
                      <tr>
                        {[a.position, a.raw, a.converted, a.check].map((label) => (
                          <th key={label} scope="col">
                            {label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {source.samples.map((r) => (
                        <tr key={r.row_no}>
                          <th scope="row">
                            {a.place} {r.source_row} {a.row}
                          </th>
                          <td>{cell(r.raw_value)}</td>
                          <td>{r.conversion_failed ? a.invalid : cell(r.standard_value)}</td>
                          <td>
                            <Link to={r.href}>{c.original}</Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}
          <p>{data.scope_note}</p>
        </>
      )}
    </PageLayout>
  );
}
