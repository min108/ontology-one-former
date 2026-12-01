import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Input, Select, Table } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import { PageHeader, PageLayout } from '../../ui';
import { ResourceState } from '../admin/shared';
import { useBuildIdentity, useLifetime } from '../build/shared';
import { c, useWorkAction } from '../build/workbenches/shared';
import { display, invoke, type Scalar } from '../ontology/objects/model';
import { read, write, type Detail, type Directory } from '../assistant/model';
import s from '../build/Build.module.css';
import { comparisonOperations, ComparisonControls, isComparison } from './ComparisonControls';

type Grid = {
  handle: string;
  columns: string[];
  row_count: number;
  preview: Record<string, Scalar>[];
  truncated: boolean;
  formula_fields?: Record<string, string>;
  sheets?: string[];
  sources: { kind: string; label: string; id: string }[];
};
type Choice = { value: string; label: string };
const operations = {
  filter: c.r9_filter,
  select: c.r9_select,
  sort: c.r9_sort,
  group_aggregate: c.r9_group_aggregate,
  join: c.r9_join,
  pivot: c.r9_pivot,
  ...comparisonOperations,
};
const measures = { count: c.r9_count, sum: c.r9_sum, avg: c.r9_avg, min: c.r9_min, max: c.r9_max };
const comparisons = {
  eq: c.r9_eq,
  ne: c.r9_ne,
  gt: c.r9_gt,
  gte: c.r9_gte,
  lt: c.r9_lt,
  lte: c.r9_lte,
  contains: c.r9_contains,
};
const templates = {
  check_report: c.r9_check_report,
  ledger_export: c.r9_ledger_export,
  free_form: c.r9_free_form,
};
const options = (dict: Record<string, string>) =>
  Object.entries(dict).map(([value, label]) => ({ value, label }));
const fields = (v: string[]) => v.map((value) => ({ value, label: value }));
const tabular = new Set([
  'object.query',
  'object.aggregate',
  'object.traverse',
  'rule.evaluate',
  'metric.evaluate',
  'semantic.search',
  'analysis.compute',
  'analysis.open',
  'analysis.inspect',
]);
export function analysisHref(conversation: string, kind: 'attachment' | 'receipt' | 'handle', id: string) {
  return '/apply/analysis?' + new URLSearchParams({ conversation, [kind]: id });
}
export default function AnalysisPage() {
  const key = useBuildIdentity().key;
  return <Workspace key={key} identity={key} />;
}
function Workspace({ identity }: { identity: string }) {
  const [params, setParams] = useSearchParams(),
    nav = useNavigate(),
    life = useLifetime(),
    action = useWorkAction();
  const cid = params.get('conversation') || '',
    source = params.get('attachment')
      ? 'a:' + params.get('attachment')
      : params.get('receipt')
        ? 'q:' + params.get('receipt')
        : '';
  const handle = params.get('handle') || '',
    sheet = params.get('sheet') || '';
  const [error, setError] = useState(''),
    [uploading, setUploading] = useState(false),
    [operation, setOp] = useState<keyof typeof operations>('group_aggregate'),
    [column, setColumn] = useState(''),
    [groups, setGroups] = useState<string[]>([]),
    [metric, setMetric] = useState('count'),
    [metricColumn, setMetricColumn] = useState(''),
    [filter, setFilter] = useState(''),
    [compare, setCompare] = useState('eq'),
    [desc, setDesc] = useState(false),
    [second, setSecond] = useState(''),
    [rightKey, setRightKey] = useState(''),
    [title, setTitle] = useState(''),
    [template, setTemplate] = useState('check_report'),
    [large, setLarge] = useState(false);
  const uploadInput = useRef<HTMLInputElement>(null);
  const directory = useQuery({
    queryKey: ['analysis-chats', identity],
    queryFn: ({ signal }) => read<Directory>('workspaces/analyst', signal),
  });
  const detail = useQuery({
    queryKey: ['analysis-chat', identity, cid],
    enabled: !!cid,
    queryFn: ({ signal }) => read<Detail>('conversations/' + encodeURIComponent(cid), signal),
    retry: false,
  });
  const base = { conversation_id: cid };
  function setQuery(values: Record<string, string>) {
    setParams(new URLSearchParams(values));
  }
  const current = useQuery({
    queryKey: ['analysis-result', identity, cid, source, handle, sheet],
    enabled: !!cid && !!(handle || source),
    retry: false,
    queryFn: ({ signal }) =>
      handle
        ? invoke<Grid>('analysis.inspect', { ...base, handle }, signal)
        : invoke<Grid>(
            'analysis.open',
            {
              ...base,
              ...(source.startsWith('a:')
                ? { attachment_id: source.slice(2), sheet }
                : { receipt_id: source.slice(2) }),
            },
            signal,
          ),
  });
  const result = current.data,
    cols = result?.columns || [];
  useEffect(() => {
    setColumn('');
    setGroups([]);
    setMetricColumn('');
    setRightKey('');
    setSecond('');
  }, [result?.handle]);
  const picks: Choice[] = [
    ...(detail.data?.attachments || [])
      .filter((a) => /\.(csv|xlsx)$/i.test(a.filename))
      .map((a) => ({ value: 'a:' + a.id, label: a.filename })),
    ...(detail.data?.runs || []).flatMap((r) =>
      r.receipts
        .filter((q) => q.status !== 'unavailable' && q.capability && tabular.has(q.capability))
        .map((q) => ({
          value: typeof q.summary?.handle === 'string' ? 'h:' + q.summary.handle : 'q:' + q.id,
          label:
            (directory.data?.tools.find((t) => t.id === q.capability)?.title || c.r9_basis_query) +
            ' · ' +
            (q.as_of || '').slice(0, 16),
        })),
    ),
  ];
  const pick = handle ? 'h:' + handle : source || undefined;
  if (handle && !picks.some((p) => p.value === pick))
    picks.unshift({ value: 'h:' + handle, label: c.r9_computed_source });
  const argsFor = (choice: string) =>
    choice.startsWith('a:') ? { attachment_id: choice.slice(2) } : { receipt_id: choice.slice(2) };
  const other = useQuery({
    queryKey: ['analysis-second', identity, cid, second],
    enabled: !!cid && operation === 'join' && !!second,
    queryFn: ({ signal }) =>
      second.startsWith('h:')
        ? invoke<Grid>('analysis.inspect', { ...base, handle: second.slice(2) }, signal)
        : invoke<Grid>('analysis.open', { ...base, ...argsFor(second) }, signal),
    retry: false,
  });
  async function create() {
    const r = await write<{ id: string }>(
      'conversations',
      { assistant: 'analyst', title: c.r9_analysis },
      life.current?.signal,
    );
    await directory.refetch();
    return r.id;
  }
  async function fileSelected(file?: File) {
    if (!file) return;
    setUploading(true);
    setError('');
    try {
      const id = cid || (await create()),
        body = new FormData();
      body.append('file', file);
      const added = await api<{ data: { id: string } }>(
        '/v2/agent/conversations/' + encodeURIComponent(id) + '/attachments',
        { method: 'POST', body, signal: life.current?.signal },
      );
      if (life.current?.signal.aborted) return;
      setQuery({ conversation: id, attachment: added.data.id });
      if (id === cid) await detail.refetch();
    } catch (e) {
      if (!life.current?.signal.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      setUploading(false);
    }
  }
  const field = column || cols[0] || '',
    nextOp = () => {
      if (!result) return;
      const numeric = result.preview.some((r) => typeof r[field] === 'number');
      const op: Record<string, unknown> = { op: operation };
      if (['filter', 'sort', 'join', 'pivot'].includes(operation)) op.column = field;
      if (['select', 'group_aggregate', 'pivot'].includes(operation)) op.columns = groups;
      if (operation === 'filter') {
        op.comparison = compare;
        op.value =
          numeric && filter.trim() !== '' && Number.isFinite(Number(filter)) ? Number(filter) : filter;
      }
      if (operation === 'sort') op.descending = desc;
      if (operation === 'join') op.right_key = rightKey || other.data?.columns[0];
      if (['group_aggregate', 'pivot'].includes(operation))
        op.measures = [
          {
            name:
              metric === 'count'
                ? c.r9_count
                : (metricColumn || field) + ' · ' + measures[metric as keyof typeof measures],
            function: metric,
            ...(metric === 'count' ? {} : { column: metricColumn || field }),
          },
        ];
      applyOperation(op);
    };
  function applyOperation(op: Record<string, unknown>) {
    if (!result) return;
    void action.run<Grid>(
      'analysis.compute',
      {
        ...base,
        handle: result.handle,
        operation: op,
        ...(operation === 'join' ? { right_handle: other.data?.handle } : {}),
      },
      (x) => setQuery({ conversation: cid, handle: x.handle }),
    );
  }
  const choose = (value: string) =>
    setQuery({
      conversation: cid,
      [value.startsWith('a:') ? 'attachment' : value.startsWith('q:') ? 'receipt' : 'handle']: value.slice(2),
    });
  return (
    <PageLayout
      variant="workbench"
      header={
        <PageHeader
          title={c.r9_analysis}
          extra={
            <Link to={'/apply/assistant' + (cid ? '?conversation=' + encodeURIComponent(cid) : '')}>
              {c.r9_back}
            </Link>
          }
        />
      }
    >
      {action.feedback}
      {directory.data?.table_analysis_enabled === false && <Alert type="info" title={c.r12_table_disabled} />}
      {error && <Alert type="error" title={error} />}
      <section className={s.card}>
        <h2>{c.r9_source}</h2>
        <div className={s.actions}>
          <label>
            {c.r9_conversation}
            <Select
              aria-label={c.r9_conversation}
              value={cid || undefined}
              options={(directory.data?.items || [])
                .filter((r) => r.status === 'active')
                .map((r) => ({ value: r.id, label: r.title }))}
              onChange={(v) => setQuery({ conversation: v })}
            />
          </label>
          <Button loading={uploading} onClick={() => uploadInput.current?.click()}>
            {c.r9_input_file}
          </Button>
          <input
            ref={uploadInput}
            hidden
            type="file"
            aria-label={c.r9_input_file}
            accept=".csv,.xlsx"
            disabled={uploading}
            onChange={(e) => {
              const f = e.currentTarget.files?.[0];
              e.currentTarget.value = '';
              void fileSelected(f);
            }}
          />
        </div>
        {!!picks.length && (
          <label>
            {c.r9_source}
            <Select aria-label={c.r9_source} value={pick} options={picks} onChange={choose} />
          </label>
        )}
        {result?.sheets && result.sheets.length > 1 && (
          <label>
            {c.r9_page}
            <Select
              aria-label={c.r9_page}
              value={sheet || result.sheets[0]}
              options={fields(result.sheets)}
              onChange={(v) => setQuery({ conversation: cid, attachment: source.slice(2), sheet: v })}
            />
          </label>
        )}
        {!picks.length && !result && <p>{c.r9_choose_source}</p>}
      </section>
      {current.error && <ResourceState error={current.error.message} reload={() => void current.refetch()} />}
      {result && (
        <>
          <section className={s.card}>
            <h2>{c.r9_preview}</h2>
            <p>
              {c.r9_source_rows} · <strong>{result.row_count}</strong> {result.truncated && c.r9_clipped}
            </p>
            <Table
              size="small"
              pagination={false}
              scroll={{ x: true }}
              rowKey={(_, i) => String(i)}
              dataSource={result.preview}
              columns={cols.map((k) => ({
                key: k,
                title: k,
                dataIndex: k,
                render: (v: Scalar) => display(v),
              }))}
            />
            <p>{c.r9_preview_note}</p>
            {result.sources.map((src) => (
              <p key={src.id}>
                {src.kind === 'attachment' ? c.r9_basis_file : c.r9_basis_query} · {src.label}
              </p>
            ))}
          </section>
          <section className={s.card}>
            <h2>{c.r9_run}</h2>
            <div className={s.actions}>
              <label>
                {c.r9_op}
                <Select
                  aria-label={c.r9_op}
                  className={s['filter-value']}
                  showSearch={{ optionFilterProp: 'label' }}
                  virtual={false}
                  value={operation}
                  options={options(operations)}
                  onChange={setOp}
                />
              </label>
              {isComparison(operation) ? (
                <ComparisonControls
                  key={result.handle + operation}
                  method={operation}
                  columns={cols}
                  symbols={result.formula_fields || {}}
                  run={applyOperation}
                  disabled={directory.data?.table_analysis_enabled === false}
                  busy={action.busy}
                />
              ) : (
                <>
                  {['filter', 'sort', 'join', 'pivot'].includes(operation) && (
                    <label>
                      {c.r9_column}
                      <Select
                        aria-label={c.r9_column}
                        value={field}
                        options={fields(cols)}
                        onChange={setColumn}
                      />
                    </label>
                  )}
                  {['select', 'group_aggregate', 'pivot'].includes(operation) && (
                    <label>
                      {operation === 'select' ? c.r9_columns : c.r9_group}
                      <Select
                        aria-label={operation === 'select' ? c.r9_columns : c.r9_group}
                        mode="multiple"
                        value={groups}
                        options={fields(cols)}
                        onChange={setGroups}
                      />
                    </label>
                  )}
                  {operation === 'filter' && (
                    <>
                      <label>
                        {c.r9_condition}
                        <Select
                          aria-label={c.r9_condition}
                          value={compare}
                          options={options(comparisons)}
                          onChange={setCompare}
                        />
                      </label>
                      <label>
                        {c.r9_value}
                        <Input value={filter} onChange={(e) => setFilter(e.target.value)} />
                      </label>
                    </>
                  )}
                  {operation === 'sort' && (
                    <Checkbox checked={desc} onChange={(e) => setDesc(e.target.checked)}>
                      {c.r9_down}
                    </Checkbox>
                  )}
                  {operation === 'join' && (
                    <>
                      <label>
                        {c.r9_second}
                        <Select
                          aria-label={c.r9_second}
                          value={second || undefined}
                          options={picks}
                          onChange={setSecond}
                        />
                      </label>
                      <label>
                        {c.r9_right_key}
                        <Select
                          aria-label={c.r9_right_key}
                          value={rightKey || other.data?.columns[0]}
                          options={fields(other.data?.columns || [])}
                          onChange={setRightKey}
                        />
                      </label>
                    </>
                  )}
                  {['group_aggregate', 'pivot'].includes(operation) && (
                    <>
                      <label>
                        {c.r9_method}
                        <Select
                          aria-label={c.r9_method}
                          value={metric}
                          options={options(measures)}
                          onChange={setMetric}
                        />
                      </label>
                      {metric !== 'count' && (
                        <label>
                          {c.r9_measure}
                          <Select
                            aria-label={c.r9_measure}
                            value={metricColumn || field}
                            options={fields(cols)}
                            onChange={setMetricColumn}
                          />
                        </label>
                      )}
                    </>
                  )}
                  <Button
                    onClick={nextOp}
                    loading={action.busy}
                    disabled={
                      directory.data?.table_analysis_enabled === false ||
                      (operation === 'join' && !other.data) ||
                      (operation === 'select' && !groups.length)
                    }
                  >
                    {c.r9_run}
                  </Button>
                </>
              )}
            </div>
            {other.error && <Alert type="error" title={other.error.message} />}
          </section>
          <section className={s.card}>
            <h2>{c.r9_make}</h2>
            <label>
              {c.r9_title}
              <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={240} />
            </label>
            <label>
              {c.r9_template}
              <Select
                aria-label={c.r9_template}
                value={template}
                options={options(templates)}
                onChange={setTemplate}
              />
            </label>
            {template === 'ledger_export' && result.row_count > 2000 && (
              <Checkbox checked={large} onChange={(e) => setLarge(e.target.checked)}>
                {c.r9_large}
              </Checkbox>
            )}
            <Button
              type="primary"
              disabled={!title.trim() || (template === 'ledger_export' && result.row_count > 2000 && !large)}
              loading={action.busy}
              onClick={() =>
                void action.run<{ id: string }>(
                  large ? 'artifact.confirm_large_detail' : 'artifact.compose',
                  { ...base, handle: result.handle, title, template, ...(large ? { confirm: true } : {}) },
                  (a) => nav('/apply/artifacts/' + a.id),
                )
              }
            >
              {c.r9_make}
            </Button>
          </section>
        </>
      )}
    </PageLayout>
  );
}
