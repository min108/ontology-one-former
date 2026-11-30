import { useMemo, useState } from 'react';
import { Alert, Button, Empty, Input, Segmented, Select, Table } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { PageHeader, PageLayout } from '../../ui';
import { useScopeStore } from '../../state/scope';
import { useSessionStore } from '../../state/session';
import { useBuildIdentity } from '../build/shared';
import { useWorkAction } from '../build/workbenches/shared';
import { GraphCanvas, type GraphData } from '../ontology/graph/GraphCanvas';
import { invoke } from '../ontology/objects/model';
import { ResourceState } from '../admin/shared';
import { f, levels, names, type Catalogue, type Element } from './model';
import s from '../build/Build.module.css';

type Result = {
  items: {
    institution: string;
    module: string;
    version: string;
    title: string;
    relation: string;
    value?: number;
    definition?: string;
    rows?: Record<string, unknown>[];
    receipt: string;
    difference?: string;
  }[];
  combined: number | null;
  limits: Record<string, number>;
};
export default function GroupPage() {
  const [params] = useSearchParams();
  const { key } = useBuildIdentity(),
    action = useWorkAction();
  const session = useSessionStore((x) => x.session);
  const [q, setQ] = useState(''),
    [tab, setTab] = useState('list'),
    [groupKey, setKey] = useState(params.get('key') || ''),
    [mode, setMode] = useState('definition'),
    [fields, setFields] = useState(''),
    [result, setResult] = useState<Result | null>(null),
    [node, setNode] = useState('');
  const scope = useScopeStore((x) => x.scopeKey);
  const resources = useQuery({
    queryKey: ['federation-catalogue', key, q],
    queryFn: ({ signal }) => invoke<Catalogue>('federation.graph', { q }, signal),
    retry: false,
    refetchOnMount: 'always',
  });
  const data = resources.isFetching ? undefined : resources.data;
  const graph = useMemo<GraphData>(
    () => ({
      nodes: (data?.nodes ?? []).map((v) => ({ ...v, status: 'published' })),
      edges: (data?.edges ?? []).map((e, i) => ({
        ...e,
        id: 'edge-' + i,
        label: e.type === 'contains' ? f.module : e.type === 'alignment' ? f.align : e.type,
      })),
      total: data?.nodes.length ?? 0,
      groups: {},
      focused: '',
      edge_limit: false,
    }),
    [data],
  );
  const pick = (id: string) => {
    setNode(id);
    const item = data?.items.find((v) => v.id === id);
    if (item) setKey(item.group_key);
  };

  const canGovern = !!session && ['modeler', 'admin', 'reviewer'].includes(session.user.role);
  return (
    <PageLayout
      header={
        <PageHeader
          title={f.title}
          lead={f.lead}
          extra={canGovern && <Link to="/govern/federation">{f.onboard}</Link>}
        />
      }
      variant="workbench"
    >
      <div className={s.stack}>
        <div className={s.toolbar}>
          <Input.Search aria-label={f.lookup} placeholder={f.lookup} allowClear onSearch={setQ} />
          <Segmented
            aria-label={f.directory}
            value={tab}
            onChange={setTab}
            options={[
              { value: 'list', label: f.directory },
              { value: 'graph', label: f.graph },
            ]}
          />
        </div>
        {(resources.isPending || resources.error) && (
          <ResourceState error={resources.error?.message} reload={() => void resources.refetch()} />
        )}
        {data && (
          <>
            {scope !== 'local' && (
              <Alert
                type="info"
                title={f.scopeNote + ' · ' + data.effective_scope.length + ' ' + f.scopeCount}
              />
            )}
            {tab === 'graph' ? (
              <section className={s.card}>
                <h2>{f.graph}</h2>
                {graph.nodes.length ? (
                  <>
                    <GraphCanvas data={graph} onSelect={pick} onOpen={pick} />
                    {node && <p>{graph.nodes.find((v) => v.id === node)?.title}</p>}
                  </>
                ) : (
                  <Empty description={f.noGraph} />
                )}
              </section>
            ) : (
              <section className={s.card}>
                <h2>{f.directory}</h2>
                <Table<Element>
                  rowKey="id"
                  dataSource={data.items}
                  size="small"
                  pagination={{ pageSize: 12, hideOnSinglePage: true }}
                  locale={{ emptyText: f.empty }}
                  columns={[
                    {
                      title: f.name,
                      render: (_, e) => (
                        <Button
                          type="link"
                          onClick={() => {
                            setKey(e.group_key);
                            setResult(null);
                          }}
                        >
                          {e.title}
                        </Button>
                      ),
                    },
                    { title: f.definition, dataIndex: 'definition' },
                    {
                      title: f.kind,
                      render: (_, e) => (terms.kinds as Record<string, string>)[e.kind] || e.kind,
                    },
                    { title: f.institution, dataIndex: 'institution' },
                    { title: f.version, dataIndex: 'release' },
                    { title: f.level, render: (_, e) => levels[e.level] },
                  ]}
                />
              </section>
            )}
            {!!data.tombstones.length && (
              <section className={s.card}>
                <h2>{f.withdrawals}</h2>
                {data.tombstones.map((v, i) => (
                  <p key={i}>
                    {v.name} · {v.reason} · {v.withdrawn_at}
                  </p>
                ))}
              </section>
            )}
          </>
        )}
        <section className={s.card}>
          <h2>{f.query}</h2>
          <div className={s.toolbar}>
            <label>
              {f.key}
              <Input
                value={groupKey}
                onChange={(e) => {
                  setKey(e.target.value);
                  setResult(null);
                }}
              />
            </label>
            <label>
              {f.mode}
              <Select
                aria-label={f.mode}
                value={mode}
                options={['definition', 'count', 'sum', 'detail'].map((v) => ({ value: v, label: names(v) }))}
                onChange={(v) => {
                  setMode(v);
                  setResult(null);
                }}
              />
            </label>
            {['sum', 'detail'].includes(mode) && (
              <label>
                {f.fields}
                <Input value={fields} onChange={(e) => setFields(e.target.value)} />
              </label>
            )}
            <Button
              type="primary"
              disabled={!groupKey.trim() || action.busy}
              onClick={() =>
                void action.run<Result>(
                  'federation.query',
                  {
                    group_key: groupKey.trim(),
                    mode,
                    ...(mode === 'sum'
                      ? { property: fields.trim() }
                      : mode === 'detail'
                        ? {
                            fields: fields
                              .split(/[,，]/)
                              .map((v) => v.trim())
                              .filter(Boolean),
                          }
                        : {}),
                  },
                  setResult,
                )
              }
            >
              {f.run}
            </Button>
          </div>
          {action.feedback}
          {result && (
            <div aria-live="polite">
              {result.items.length === 0 && <p>{f.noData}</p>}
              {result.items.map((r, i) => (
                <article key={i}>
                  <h3>
                    {r.institution} · {r.title}
                  </h3>
                  <p>
                    {r.definition ?? r.value} {r.difference}
                  </p>
                  {r.rows?.map((row, n) => (
                    <p key={n}>
                      {Object.entries(row)
                        .map(([k, v]) => k + ' ' + String(v ?? '—'))
                        .join(' · ')}
                    </p>
                  ))}
                  <small>
                    {f.receipts} {r.receipt} · {r.version}
                  </small>
                </article>
              ))}
              {result.combined !== null && (
                <p>
                  {f.combined} {result.combined}
                </p>
              )}
              {Object.keys(result.limits).length > 0 && (
                <p>
                  {f.limits} ·{' '}
                  {Object.entries(result.limits)
                    .map(([k, v]) => k + ' ' + v)
                    .join(' · ')}
                </p>
              )}
            </div>
          )}
        </section>
        <Link to="/group/links">{f.old}</Link>
      </div>
    </PageLayout>
  );
}
