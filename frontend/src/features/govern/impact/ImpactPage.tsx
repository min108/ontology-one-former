import { Alert, Button, Checkbox, Input, Pagination, Segmented, Select } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { PageHeader, PageLayout, SplitView } from '../../../ui';
import { useSessionStore } from '../../../state/session';
import { ResourceState, useResource } from '../../admin/shared';
import styles from '../../build/Build.module.css';
import { kindLabel, statusLabel, workHref } from '../../build/projects/model';
import { ImpactAssignment } from './ImpactAssignment';
import {
  copy,
  pageIndex,
  statuses,
  type ImpactSource,
  type ImpactReceipt,
  type ImpactTarget,
  type ImpactHistory,
  type ImpactScope,
  type ListPage,
} from './model';

type Filters = (fields: Record<string, string>) => void;
function Filter({
  name,
  value,
  options,
  change,
}: {
  name: string;
  value: string;
  options: [string, string][];
  change: (value: string) => void;
}) {
  return (
    <Select
      aria-label={name}
      value={value}
      options={options.map(([v, label]) => ({ value: v, label }))}
      onChange={change}
    />
  );
}
function ScopeResults({
  sourceId,
  params,
  change,
  canReview,
}: {
  sourceId: string;
  params: URLSearchParams;
  change: Filters;
  canReview: boolean;
}) {
  const depth = params.get('depth') === '1' ? '1' : '2',
    level = params.get('level') || 'all',
    relation = params.get('relation_status') || 'all',
    page = pageIndex(params.get('page')),
    historyPage = pageIndex(params.get('history_page'));
  const historyMode = params.get('tab') === 'history';
  const args = new URLSearchParams({
      source_id: sourceId,
      depth,
      level,
      relation_status: relation,
      page: String(page),
      page_size: '12',
    }),
    preview = useResource<ImpactScope>('/impact/preview?' + args);
  const history = useResource<ListPage<ImpactHistory>>(
    '/impact/history?' +
      new URLSearchParams({ source_id: sourceId, page: String(historyPage), page_size: '8' }),
    historyMode,
  );
  const data = preview.data;
  return !data || preview.error ? (
    <ResourceState error={preview.error} reload={preview.reload} />
  ) : (
    <ResultPane
      key={data.source.id + '/' + data.source.version}
      data={data}
      canReview={canReview}
      filters={{ depth, level, relation, page, historyPage }}
      historyMode={historyMode}
      history={history}
      change={change}
      reload={preview.reload}
    />
  );
}
function ResultPane({
  data,
  canReview,
  filters,
  historyMode,
  history,
  change,
  reload,
}: {
  data: ImpactScope;
  canReview: boolean;
  filters: { depth: string; level: string; relation: string; page: number; historyPage: number };
  historyMode: boolean;
  history: ReturnType<typeof useResource<ListPage<ImpactHistory>>>;
  change: Filters;
  reload: () => void;
}) {
  const [selected, setSelected] = useState<ImpactTarget[]>([]),
    [base, setBase] = useState<{ targets: ImpactTarget[]; depth: number }>(),
    [receipt, setReceipt] = useState<ImpactReceipt>();
  const { source } = data;
  function toggle(row: ImpactTarget) {
    setSelected((old) =>
      old.some((x) => x.id === row.id)
        ? old.filter((x) => x.id !== row.id)
        : old.length < 30
          ? [...old, row]
          : old,
    );
  }
  function selectPage() {
    setSelected((old) => {
      const known = new Set(old.map((row) => row.id));
      return [...old, ...data.items.filter((row) => !known.has(row.id))].slice(0, 30);
    });
  }
  const pages = (key: string, value: number, total: number, size: number) => (
    <Pagination
      current={value}
      total={total}
      pageSize={size}
      showSizeChanger={false}
      hideOnSinglePage
      onChange={(n) => change({ [key]: String(n) })}
    />
  );
  return (
    <article className={styles.card}>
      <h2>
        <Link to={workHref(source.kind, source.id)}>{source.title}</Link> · V{source.version}
      </h2>
      {source.summary && <p>{source.summary}</p>}
      {data.last_change && (
        <details>
          <summary>{copy.updated}</summary>
          <p>
            V{data.last_change.version} · {data.last_change.created_at.slice(0, 16).replace('T', ' ')} ·{' '}
            {data.last_change.reason}
          </p>
        </details>
      )}
      <Segmented
        aria-label={copy.title}
        value={historyMode ? 'history' : 'scope'}
        options={[
          { value: 'scope', label: copy.scope },
          { value: 'history', label: copy.history },
        ]}
        onChange={(v) => change({ tab: String(v) })}
      />
      {receipt && (
        <section aria-label={copy.receipt}>
          <h3>{copy.receipt}</h3>
          <p>
            {copy.created} {receipt.created_count} · {copy.reused} {receipt.existing_count}
          </p>
          <ul>
            {[...receipt.created, ...receipt.existing].map((r) => (
              <li key={r.id}>
                <Link to={workHref('task', r.id)}>{r.title}</Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {historyMode ? (
        !history.data || history.error ? (
          <ResourceState error={history.error} reload={history.reload} />
        ) : (
          <section>
            <h3>{copy.history}</h3>
            {!history.data.items.length && <p>{copy.noHistory}</p>}
            {history.data.items.map((r) => (
              <article key={r.id} className={styles['object-row']}>
                <Link to={workHref('task', r.id)}>{r.title}</Link>
                <p>
                  {statusLabel(r.status)} · {r.payload.owner} · {r.payload.due_date}
                </p>
                <p>
                  {copy.originVersion} V{r.payload.source_version} · {copy.targetVersion} V
                  {r.payload.target_version}
                </p>
                <p>{r.payload.change_reason}</p>
              </article>
            ))}
            {pages('history_page', filters.historyPage, history.data.total, 8)}
          </section>
        )
      ) : (
        <section className={styles.stack}>
          <h3>{copy.scope}</h3>
          <p>
            {copy.direct} {data.counts.direct} · {copy.indirect} {data.counts.indirect} · {copy.candidate}{' '}
            {data.counts.candidate}
          </p>
          <div className={styles.toolbar}>
            <Filter
              name={copy.depth}
              value={filters.depth}
              options={[
                ['1', copy.one],
                ['2', copy.two],
              ]}
              change={(v) => {
                setSelected([]);
                change({ depth: v, page: '1' });
              }}
            />
            <Filter
              name={copy.level}
              value={filters.level}
              options={[
                ['all', copy.all],
                ['direct', copy.direct],
                ['indirect', copy.indirect],
              ]}
              change={(v) => change({ level: v, page: '1' })}
            />
            <Filter
              name={copy.relation}
              value={filters.relation}
              options={[['all', copy.all], ...(Object.entries(copy.statuses) as [string, string][])]}
              change={(v) => change({ relation_status: v, page: '1' })}
            />
          </div>
          {data.coverage.truncated && <Alert title={copy.limited} type="warning" />}
          <details>
            <summary>{copy.coverage}</summary>
            <p>{data.disclaimer}</p>
            <p>{data.coverage.note}</p>
            <p>
              {copy.scanned} {data.coverage.scanned_paths} · {copy.cap} {data.coverage.exploration_limit} ·{' '}
              {copy.perLevel} {data.coverage.path_scan_limit_per_level}
            </p>
          </details>
          {canReview && (
            <div className={styles.toolbar}>
              <Button disabled={!data.items.length || selected.length === 30} onClick={selectPage}>
                {copy.pickPage}
              </Button>
              <Button disabled={!selected.length} onClick={() => setSelected([])}>
                {copy.clear}
              </Button>
              <span aria-live="polite">
                {copy.selected} {selected.length} / 30
              </span>
              <Button
                type="primary"
                disabled={!selected.length}
                onClick={() => setBase({ targets: [...selected], depth: Number(filters.depth) })}
              >
                {copy.assign}
              </Button>
            </div>
          )}
          {!data.items.length && <p>{copy.noTargets}</p>}
          {data.items.map((row) => {
            const checked = selected.some((x) => x.id === row.id);
            return (
              <article key={row.id} className={styles['object-row']}>
                {canReview && (
                  <Checkbox
                    aria-label={row.title}
                    checked={checked}
                    disabled={!checked && selected.length === 30}
                    onChange={() => toggle(row)}
                  />
                )}{' '}
                <Link to={workHref(row.kind, row.id)}>{row.title}</Link> · V{row.version}
                <p>
                  {row.level === 1 ? copy.direct : copy.indirect} · {statuses(row.relation_status)} ·{' '}
                  {kindLabel(row.kind)}
                </p>
                <details>
                  <summary>
                    {copy.paths} ({row.path_count})
                  </summary>
                  <p>{row.review_hint}</p>
                  {row.paths.map((path, i) => (
                    <ol key={i}>
                      {path.map((edge) => (
                        <li key={edge.id}>
                          <Link to={workHref(edge.from_kind, edge.from_id)}>{edge.from_title}</Link> →{' '}
                          <Link to={workHref(edge.to_kind, edge.to_id)}>{edge.to_title}</Link>
                          <p>
                            {edge.label} · {statuses(edge.status)} · {edge.basis}
                          </p>
                        </li>
                      ))}
                    </ol>
                  ))}
                </details>
              </article>
            );
          })}
          {pages('page', filters.page, data.total, 12)}
        </section>
      )}
      {base && (
        <ImpactAssignment
          source={source}
          targets={base.targets}
          depth={base.depth}
          close={() => setBase(undefined)}
          done={(value) => {
            setReceipt(value);
            setBase(undefined);
            setSelected([]);
            reload();
            history.reload();
          }}
        />
      )}
    </article>
  );
}
export default function ImpactPage() {
  const [params, setParams] = useSearchParams();
  function change(fields: Record<string, string>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(fields)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );
  }
  const page = pageIndex(params.get('source_page')),
    kind = params.get('kind') ?? '',
    q = params.get('q') ?? '';
  const query = useResource<ListPage<ImpactSource>>(
    '/impact/sources?' + new URLSearchParams({ q, kind, page: String(page), page_size: '8' }),
  );
  const sourceId = params.get('source') || params.get('node') || query.data?.items[0]?.id;
  const session = useSessionStore((s) => s.session);
  return (
    <PageLayout
      variant="workbench"
      header={
        <PageHeader
          title={copy.title}
          extra={
            <nav className={styles.actions}>
              <Link to="/maintenance">{copy.maintenance}</Link>
              <Link to="/work">{copy.viewTasks}</Link>
            </nav>
          }
        />
      }
    >
      {!query.data || query.error ? (
        <ResourceState error={query.error} reload={query.reload} />
      ) : (
        <SplitView
          list={
            <section className={styles.stack}>
              <h2>{copy.source}</h2>
              <Input.Search
                type="search"
                aria-label={copy.search}
                placeholder={copy.search}
                value={q}
                allowClear
                onChange={(e) => change({ q: e.target.value, source_page: '1' })}
              />
              <Filter
                name={copy.allKinds}
                value={kind}
                options={[
                  ['', copy.allKinds],
                  ...['rule', 'data', 'skill', 'knowledge', 'material'].map(
                    (k) => [k, kindLabel(k)] as [string, string],
                  ),
                ]}
                change={(v) => change({ kind: v, source_page: '1' })}
              />
              {query.data.items.map((item) => (
                <button
                  key={item.id}
                  className={styles.pick}
                  aria-current={sourceId === item.id}
                  onClick={() =>
                    change({
                      source: item.id,
                      tab: 'scope',
                      level: 'all',
                      relation_status: 'all',
                      page: '1',
                      history_page: '1',
                    })
                  }
                >
                  <strong>{item.title}</strong>
                  <span>
                    {kindLabel(item.kind)} · V{item.version}
                  </span>
                </button>
              ))}
              {!query.data.items.length && <p>{copy.noSources}</p>}
              <Pagination
                current={page}
                total={query.data.total}
                pageSize={8}
                showSizeChanger={false}
                hideOnSinglePage
                onChange={(v) => change({ source_page: String(v) })}
              />
            </section>
          }
        >
          {sourceId ? (
            <ScopeResults
              key={sourceId}
              sourceId={sourceId}
              params={params}
              change={change}
              canReview={!!session?.permissions.can_review && !session.workspace.readonly}
            />
          ) : (
            <p>{copy.noSources}</p>
          )}
        </SplitView>
      )}
    </PageLayout>
  );
}
