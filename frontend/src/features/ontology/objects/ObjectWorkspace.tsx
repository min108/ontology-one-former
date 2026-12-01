import ObjectSuggestions from '../../build/workbenches/ObjectSuggestions';
import { Alert, Button, Input, Select, Table } from 'antd';
import { Fragment, useState } from 'react';
import { terms } from '../../../i18n/zh-CN';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useBuildIdentity } from '../../build/shared';
import { ResourceState, useResource } from '../../admin/shared';
import type { ElementListResult } from '../../../api/generated/types';
import { PageHeader, PageLayout, StatusTag, FoldRow } from '../../../ui';
import styles from '../../build/Build.module.css';
import { QuestionPanel } from './QuestionPanel';
import { BindingPanel } from './BindingPanel';
import {
  c,
  display,
  useRead,
  type Groups,
  type Instance,
  type ObjectSchema,
  type Page,
  type Receipt,
} from './model';

export function ReceiptView({ receipt }: { receipt: Receipt }) {
  return (
    <FoldRow title={c.r5_receipt} summary={c.r5_scan + ' ' + receipt.scanned_rows}>
      {receipt.truncated && <Alert type="warning" title={c.r5_partial} />}
      <p>
        {c.r5_scan} {receipt.scanned_rows} · {c.r5_matches} {receipt.matched_rows}
        {receipt.evaluated_rows !== undefined &&
          ` · ${terms.assetRecords.evaluatedRows} ${receipt.evaluated_rows}`}
      </p>
      <ul>
        {receipt.bindings.map((b) => (
          <li key={b.id}>
            {c.r5_source_version} {b.source_version} · {b.source_id}
          </li>
        ))}
      </ul>
      <small>{receipt.id}</small>
    </FoldRow>
  );
}
function TableView({ schema }: { schema: ObjectSchema }) {
  const [params] = useSearchParams();
  const initialConditions = () => {
    try {
      const value: unknown = JSON.parse(params.get('keys') ?? '{}');
      if (!value || typeof value !== 'object' || Array.isArray(value)) return [];
      return Object.entries(value)
        .filter(
          ([key, v]) => schema.identity.includes(key) && ['string', 'number', 'boolean'].includes(typeof v),
        )
        .map(([property, v]) => ({ property, op: 'eq', value: String(v) }));
    } catch {
      return [];
    }
  };
  const live = schema.bindings.filter((b) => b.status === 'published');
  const [binding, setBinding] = useState(live.find((b) => b.id === params.get('binding'))?.id ?? live[0]?.id),
    [page, setPage] = useState(0),
    [field, setField] = useState(''),
    [op, setOp] = useState('eq'),
    [text, setText] = useState(''),
    [conditions, setConditions] =
      useState<{ property: string; op: string; value: string }[]>(initialConditions),
    [selected, setSelected] = useState<Instance>(),
    [link, setLink] = useState(''),
    [measure, setMeasure] = useState(''),
    [group, setGroup] = useState(''),
    [tally, setTally] = useState<{ group_by: string[]; measures: object[] } | null>(null);
  const current = live.find((b) => b.id === binding)?.id ?? live[0]?.id;
  const body = { object_type: schema.id, binding_id: current, where: conditions };
  const data = useRead<Page>('object.query', { ...body, offset: page * 25, limit: 25 }, Boolean(current));
  const totals = useRead<Groups>('object.aggregate', { ...body, ...tally }, Boolean(current && tally));
  const relation = schema.relations.find((r) => r.id === link);
  const related = useRead<Page>(
    'object.traverse',
    {
      from: selected && {
        object_type: selected.object_ref.object_type,
        binding_id: selected.object_ref.binding_id,
        key: selected.object_ref.key,
      },
      link,
      direction: relation?.direction,
      limit: 20,
    },
    Boolean(selected && relation),
  );
  function reset() {
    setPage(0);
    setSelected(undefined);
    setLink('');
    setTally(null);
  }
  const fields = schema.properties.map((p) => ({ label: p.name, value: p.key }));
  const opts = schema.properties
    .filter((p) => ['decimal', 'integer'].includes(p.datatype))
    .map((p) => ({ label: p.name, value: p.key }));
  const open = (row: Instance) => {
    setSelected(row);
    setLink('');
  };
  if (!live.length) return null;
  return (
    <section className={styles.card}>
      <h2>{c.r5_instances}</h2>
      <div className={styles.actions}>
        <Select
          aria-label={c.r5_object_sources}
          value={current}
          options={live.map((b) => ({ value: b.id, label: b.sheet_name || b.source_id }))}
          onChange={(v) => {
            setBinding(v);
            reset();
          }}
        />
        <Select
          aria-label={c.r5_filter_property}
          placeholder={c.r5_filter_property}
          allowClear
          value={field || undefined}
          options={fields}
          onChange={(v) => setField(v ?? '')}
        />
        <Select
          aria-label={c.r5_filter_op}
          value={op}
          options={[
            { value: 'eq', label: c.r5_eq },
            { value: 'gt', label: c.r5_gt },
            { value: 'lt', label: c.r5_lt },
            { value: 'contains', label: c.r5_contains },
          ]}
          onChange={setOp}
        />
        <Input
          aria-label={c.r5_filter_value}
          placeholder={c.r5_enter_text}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <Button
          onClick={() => {
            setConditions(field && text ? [{ property: field, op, value: text }] : []);
            reset();
          }}
        >
          {c.r5_filters}
        </Button>
      </div>
      {data.error && <Alert type="error" title={data.error.message} />}
      {data.data && (
        <>
          <Table
            size="small"
            rowKey={(row) => JSON.stringify(row.object_ref)}
            scroll={{ x: 'max-content' }}
            dataSource={data.data.items}
            pagination={false}
            columns={[
              ...schema.properties.map((p) => ({
                title: p.name,
                render: (_: unknown, row: Instance) => display(row.values[p.key]),
              })),
              {
                title: c.r5_detail,
                render: (_: unknown, row: Instance) => (
                  <Button type="link" onClick={() => open(row)}>
                    {c.r5_reading}
                  </Button>
                ),
              },
            ]}
          />
          <div className={styles.actions}>
            <Button
              disabled={!page}
              onClick={() => {
                setPage(page - 1);
                setSelected(undefined);
              }}
            >
              {c.r5_previous}
            </Button>
            <span>
              {page + 1} / {Math.max(1, Math.ceil(data.data.total / 25))} · {data.data.total} {c.r5_rows}
            </span>
            <Button
              disabled={(page + 1) * 25 >= data.data.total}
              onClick={() => {
                setPage(page + 1);
                setSelected(undefined);
              }}
            >
              {c.r5_next}
            </Button>
          </div>
          <ReceiptView receipt={data.data.receipt} />
        </>
      )}
      {selected && (
        <section aria-label={c.r5_detail}>
          <h3>{c.r5_detail}</h3>
          <dl>
            {schema.properties.map((p) => (
              <div key={p.key}>
                <dt>{p.name}</dt>
                <dd>{display(selected.values[p.key])}</dd>
              </div>
            ))}
          </dl>
          <p>
            {c.r5_source_row} · {selected.object_ref.row_ref.sheet}{' '}
            {selected.object_ref.row_ref.source_row ?? selected.object_ref.row_ref.mapping_id}
          </p>
          {schema.relations.length > 0 && (
            <Select
              aria-label={c.r5_choose_link}
              placeholder={c.r5_choose_link}
              value={link || undefined}
              onChange={setLink}
              options={schema.relations.map((r) => ({ value: r.id, label: r.title }))}
            />
          )}
          {related.error && <Alert type="error" title={related.error.message} />}
          {related.data && (
            <ul>
              {related.data.items.length ? (
                related.data.items.map((i) => (
                  <li key={JSON.stringify(i.object_ref)}>
                    {Object.values(i.values).map(display).join(' · ')}
                  </li>
                ))
              ) : (
                <li>{c.r5_empty_related}</li>
              )}
            </ul>
          )}
        </section>
      )}
      <FoldRow title={c.r5_aggregate} summary={c.r5_amounts}>
        <div className={styles.actions}>
          <Select
            aria-label={c.r5_group}
            placeholder={c.r5_group}
            options={fields}
            allowClear
            value={group || undefined}
            onChange={(v) => setGroup(v ?? '')}
          />
          <Select
            aria-label={c.r5_measure}
            placeholder={c.r5_measure}
            options={opts}
            allowClear
            value={measure || undefined}
            onChange={(v) => setMeasure(v ?? '')}
          />
          <Button
            onClick={() =>
              setTally({
                group_by: group ? [group] : [],
                measures: [
                  { as: 'n', agg: 'count' },
                  ...(measure ? [{ as: 'total', agg: 'sum', property: measure }] : []),
                ],
              })
            }
          >
            {c.r5_aggregate}
          </Button>
        </div>
        {totals.error && <Alert type="error" title={totals.error.message} />}
        {totals.data && (
          <>
            <Table
              pagination={false}
              size="small"
              rowKey={(r) => JSON.stringify(r)}
              dataSource={totals.data.items}
              columns={Object.keys(totals.data.items[0] ?? {}).map((k) => ({
                title:
                  k === 'n'
                    ? c.r5_count
                    : k === 'total'
                      ? c.r5_sum
                      : schema.properties.find((p) => p.key === k)?.name,
                dataIndex: k,
              }))}
            />
            <ReceiptView receipt={totals.data.receipt} />
          </>
        )}
      </FoldRow>
    </section>
  );
}
function LocatedRow({ schema, params }: { schema: ObjectSchema; params: URLSearchParams }) {
  const binding = params.get('binding');
  const position = {
    row_no: Number(params.get('ledger_row')),
    binding_version: Number(params.get('binding_version')),
    source_version: Number(params.get('source_version')),
  };
  const valid = !!binding && Object.values(position).every((v) => Number.isSafeInteger(v) && v > 0);
  const found = useRead<Page>(
    'object.query',
    { object_type: schema.id, binding_id: binding, position },
    valid,
  );
  const instance = found.data?.items[0];
  if (!valid) return <Alert type="warning" title={c.r12_original_position_invalid} />;
  if (found.error || !found.data)
    return <ResourceState error={found.error?.message} reload={() => void found.refetch()} />;
  return (
    <section className={styles.card} aria-label={c.r5_source_row}>
      <h2>
        {c.r5_source_row}
        {instance && (
          <>
            {' '}
            · {instance.object_ref.row_ref.sheet} · {terms.assetRecords.place}{' '}
            {instance.object_ref.row_ref.source_row} {terms.assetRecords.row}
          </>
        )}
      </h2>
      {instance ? (
        <dl className={styles.metadata}>
          {schema.properties
            .filter((field) => Object.hasOwn(instance.values, field.key))
            .map((field) => (
              <Fragment key={field.key}>
                <dt>{field.name}</dt>
                <dd>{display(instance.values[field.key])}</dd>
              </Fragment>
            ))}
        </dl>
      ) : (
        <p>{c.r12_original_position_empty}</p>
      )}
      <ReceiptView receipt={found.data.receipt} />
    </section>
  );
}

function ObjectDetail({ id }: { id: string }) {
  const [params] = useSearchParams();
  const schema = useRead<ObjectSchema>('semantic.schema', { object_type: id });
  const value = schema.data;
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={value?.title || c.r5_objects}
          lead={value?.summary}
          back={{ href: '/ontology/objects', label: c.r5_objects }}
          status={value && <StatusTag status={value.status} />}
          extra={<Link to={'/ontology/elements/' + encodeURIComponent(id)}>{c.r5_open_element}</Link>}
        />
      }
    >
      {!value || schema.error ? (
        <ResourceState error={schema.error?.message} reload={() => void schema.refetch()} />
      ) : params.has('ledger_row') ? (
        <LocatedRow schema={value} params={params} />
      ) : (
        <>
          <ObjectSuggestions id={id} />
          <TableView key={id + ':' + value.bindings.map((b) => b.version).join(',')} schema={value} />
          <section className={styles.card}>
            <FoldRow title={c.r5_fields} summary={value.properties.length}>
              <ul>
                {value.properties.map((p) => (
                  <li key={p.key}>
                    {p.name}
                    {value.identity.includes(p.key) && ' · ' + c.r5_key}
                  </li>
                ))}
              </ul>
            </FoldRow>
          </section>
          <BindingPanel schema={value} reload={() => void schema.refetch()} />
          <QuestionPanel id={id} kind="object_type" />
          {value.declarations.length > 0 && (
            <section className={styles.card}>
              <h2>{c.r5_view_rule}</h2>
              <ul>
                {value.declarations.map((d) => (
                  <li key={d.id}>
                    <Link to={'/ontology/elements/' + encodeURIComponent(d.id)}>{d.title}</Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </PageLayout>
  );
}
export default function ObjectWorkspace() {
  const { id } = useParams(),
    { key } = useBuildIdentity();
  const [q, setQ] = useState(''),
    [term, setTerm] = useState(''),
    [page, setPage] = useState(1);
  const params = new URLSearchParams({ kind: 'object_type', q: term, page: String(page), page_size: '25' });
  const list = useResource<ElementListResult>('/v2/elements?' + params, !id);
  if (id) return <ObjectDetail key={key + id} id={id} />;
  return (
    <PageLayout variant="list" header={<PageHeader title={c.r5_objects} lead={c.r5_flow_guide} />}>
      <Input.Search
        aria-label={c.r2_catalog_search}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onSearch={(v) => {
          setTerm(v);
          setPage(1);
        }}
      />
      {list.error || !list.data ? (
        <ResourceState error={list.error} reload={list.reload} />
      ) : (
        <Table
          rowKey="id"
          dataSource={list.data.data.items}
          pagination={{
            current: page,
            total: list.data.data.total,
            pageSize: 25,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            {
              title: c.r5_title,
              render: (_, row) => (
                <Link to={'/ontology/objects/' + encodeURIComponent(row.id)}>{row.title}</Link>
              ),
            },
            { title: c.r4bl_summary, dataIndex: 'summary' },
            { title: c.r4bl_status, render: (_, row) => <StatusTag status={row.status} /> },
          ]}
          locale={{ emptyText: c.r5_no_objects }}
        />
      )}
    </PageLayout>
  );
}
