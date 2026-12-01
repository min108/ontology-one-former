import { Button, Modal } from 'antd';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { useResource, ResourceState } from '../admin/shared';
import shared from '../build/Build.module.css';
import styles from './AssetRecords.module.css';

const c = terms.assetRecords;
export type FieldRow = {
  row_no: number;
  source_row: number;
  raw_value: unknown;
  standard_value: unknown;
  conversion_failed: boolean;
  values: Record<string, unknown>;
  href: string;
};
export type FieldSource = {
  source_id: string;
  org_title: string;
  dataset_title: string;
  source_label: string;
  source_column: string;
  sheet: string;
  href: string;
  mapping_href: string;
  batch_number: number;
  mapping_version: number;
  transform: string;
  grain: string;
  grain_confirmed: boolean;
};
export type InstancePageMeta = { total: number; page: number; page_size: number };
type Option = { id: string; title: string };
export type InstanceDirectory = InstancePageMeta & {
  standard: { title: string; version: number };
  available: boolean;
  summary: {
    records: number;
    units: number;
    datasets: number;
    fields: number;
    nonempty: number;
    user_records: number;
    demo_records: number;
    empty: number;
  };
  sources: (FieldSource & { records: number; empty: number; samples: FieldRow[] })[];
  filters: { organizations: Option[]; datasets: Option[] };
  scope_note: string;
};
export const count = (n: number) => n.toLocaleString('zh-CN');
export const positive = (s: string | null) => (s && /^[1-9]\d{0,8}$/.test(s) ? Number(s) : 1);
export const cell = (value: unknown) =>
  value === null || value === undefined || (typeof value === 'string' && !value.trim())
    ? c.emptyValue
    : typeof value === 'object'
      ? JSON.stringify(value)
      : String(value);
const transformations: Record<string, string> = c.transforms;

function Pager({ data, change }: { data: InstancePageMeta; change: (page: number) => void }) {
  const pages = Math.ceil(data.total / data.page_size);
  if (pages <= 1) return null;
  return (
    <div className={shared.toolbar}>
      <span>
        {c.total} {count(data.total)} · {c.place} {data.page} / {pages} {c.page}
      </span>
      <Button aria-label={c.prev} disabled={data.page <= 1} onClick={() => change(data.page - 1)}>
        {c.prev}
      </Button>
      <Button aria-label={c.next} disabled={data.page >= pages} onClick={() => change(data.page + 1)}>
        {c.next}
      </Button>
    </div>
  );
}

function Rows({
  base,
  source,
  page,
  change,
  close,
}: {
  base: string;
  source: string;
  page: number;
  change: (page: number) => void;
  close: () => void;
}) {
  const query = new URLSearchParams({ source_id: source, page: String(page), page_size: '10' });
  const reply = useResource<InstancePageMeta & { source: FieldSource; items: FieldRow[] }>(
    base + '/rows?' + query,
  );
  const data = reply.data;
  return (
    <Modal open title={c.dialog} width="min(var(--zy-drawer-wide), 95vw)" onCancel={close} footer={null}>
      {reply.error || !data ? (
        <ResourceState error={reply.error} reload={reply.reload} />
      ) : (
        <div className={shared.stack}>
          <p>
            {data.source.org_title} · {data.source.dataset_title} · {data.source.sheet} ·{' '}
            {data.source.source_column} · {data.source.source_label}
          </p>
          <div className={styles.scroll}>
            <table className={styles.table}>
              <thead>
                <tr>
                  {[c.position, c.raw, c.converted, c.check].map((h) => (
                    <th scope="col" key={h}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((row) => (
                  <tr key={row.row_no}>
                    <th scope="row">
                      {c.place} {row.source_row} {c.row}
                    </th>
                    <td>{cell(row.raw_value)}</td>
                    <td>{row.conversion_failed ? c.invalid : cell(row.standard_value)}</td>
                    <td>
                      <Link to={row.href}>{c.full}</Link>
                      <details>
                        <summary>{c.expand}</summary>
                        <dl>
                          {Object.entries(row.values).map(([name, value]) => (
                            <div key={name}>
                              <dt>{name}</dt>
                              <dd>{cell(value)}</dd>
                            </div>
                          ))}
                        </dl>
                      </details>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager data={data} change={change} />
        </div>
      )}
    </Modal>
  );
}

export function RecordFilter({
  label,
  accessible,
  value,
  options,
  all,
  change,
}: {
  label: string;
  accessible: string;
  value: string;
  options: Option[];
  all: string;
  change: (v: string) => void;
}) {
  return (
    <label className={shared.field}>
      {label}
      <select
        className={styles.choice}
        aria-label={accessible}
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        <option value="">{all}</option>
        {options.map((o) => (
          <option key={o.id} value={o.id}>
            {o.title}
          </option>
        ))}
      </select>
    </label>
  );
}

export default function AssetRecords({
  standardId,
  snapshotVersion,
}: {
  standardId: string;
  snapshotVersion?: number;
}) {
  const location = useLocation(),
    navigate = useNavigate(),
    params = new URLSearchParams(location.search);
  const base = '/data-instances/' + encodeURIComponent(standardId);
  const org = params.get('instance_org') ?? '',
    ledger = params.get('instance_dataset') ?? '',
    kind = params.get('instance_kind') ?? '',
    source = params.get('instance_source') ?? '';
  const query = new URLSearchParams({
    org_id: org,
    dataset_id: ledger,
    source_kind: kind,
    page: String(positive(params.get('instance_page'))),
    page_size: '6',
  });
  const reply = useResource<InstanceDirectory>(base + '?' + query);
  const data = reply.data;
  function apply(changes: Record<string, string>) {
    const next = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    navigate(
      { pathname: location.pathname, search: next.toString(), hash: location.hash },
      { replace: true, state: location.state },
    );
  }
  const filter = (changes: Record<string, string>) =>
    apply({ ...changes, instance_page: '', instance_source: '', instance_row_page: '' });
  return (
    <section id="data-instances" aria-label={c.title} className={shared.card}>
      <div className={shared.toolbar}>
        <h2>{c.title}</h2>
        <Link
          to={
            '/graph?' +
            new URLSearchParams({
              view: 'instances',
              node: standardId,
              ...(ledger ? { dataset_id: ledger } : {}),
              ...(org ? { org_id: org } : {}),
            })
          }
        >
          {c.graph}
        </Link>
        <Button onClick={reply.reload} disabled={reply.refreshing}>
          {c.refresh}
        </Button>
      </div>
      {reply.error || !data ? (
        <ResourceState error={reply.error} reload={reply.reload} />
      ) : (
        <>
          {snapshotVersion !== undefined && snapshotVersion !== data.standard.version && (
            <p role="status">
              {c.history} {snapshotVersion} · {c.current} {data.standard.version}
            </p>
          )}
          <dl className={styles.figures}>
            {(
              [
                [c.records, data.summary.records],
                [c.org, data.summary.units],
                [c.batches, data.summary.datasets],
                [c.fields, data.summary.fields],
                [c.nonempty, data.summary.nonempty],
              ] as const
            ).map(([name, n]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{count(n)}</dd>
              </div>
            ))}
          </dl>
          <p>
            {c.user} {count(data.summary.user_records)} · {c.demo} {count(data.summary.demo_records)} ·{' '}
            {c.empty} {count(data.summary.empty)}
          </p>
          <div className={shared.toolbar}>
            <RecordFilter
              label={c.org}
              accessible={c.organizations}
              value={org}
              options={data.filters.organizations}
              all={c.allOrgs}
              change={(value) => filter({ instance_org: value, instance_dataset: '' })}
            />
            <RecordFilter
              label={c.ledger}
              accessible={c.datasets}
              value={ledger}
              options={data.filters.datasets}
              all={c.allLedgers}
              change={(value) => filter({ instance_dataset: value })}
            />
            <RecordFilter
              label={c.kind}
              accessible={c.origin}
              value={kind}
              options={[
                { id: 'user', title: c.user },
                { id: 'demo', title: c.demo },
              ]}
              all={c.allKinds}
              change={(value) => filter({ instance_kind: value })}
            />
          </div>
          {data.sources.length ? (
            data.sources.map((source) => (
              <article className={shared.card} key={source.source_id}>
                <div className={shared.toolbar}>
                  <h3>
                    <Link to={source.href}>{source.dataset_title}</Link>
                  </h3>
                  <span>
                    {source.org_title} · {source.source_label}
                  </span>
                </div>
                <p>
                  {source.sheet} · {source.source_column} → {data.standard.title}
                </p>
                <p>
                  {c.batch} {source.batch_number} · {c.mappingVersion} {source.mapping_version || 1} ·{' '}
                  {transformations[source.transform] ?? source.transform} · {c.records}{' '}
                  {count(source.records)} · {c.empty} {count(source.empty)}
                </p>
                <p>
                  {source.grain} {!source.grain_confirmed && c.grainPending}
                </p>
                <ul>
                  {source.samples.map((row) => (
                    <li key={row.row_no}>
                      <Link to={row.href}>
                        {c.place} {row.source_row} {c.row} · {cell(row.raw_value)}
                      </Link>
                    </li>
                  ))}
                </ul>
                <div className={shared.toolbar}>
                  <Button onClick={() => apply({ instance_source: source.source_id, instance_row_page: '' })}>
                    {c.open}
                  </Button>
                  <Link to={source.mapping_href}>{c.mapping}</Link>
                </div>
              </article>
            ))
          ) : (
            <div>
              <h3>{data.available ? c.none : c.inactive}</h3>
              <p>{data.available ? c.emptyHelp : c.inactiveHelp}</p>
              <Link to="/datasets">{c.intake}</Link>
            </div>
          )}
          <Pager data={data} change={(v) => apply({ instance_page: String(v) })} />
          <details>
            <summary>{c.scope}</summary>
            <p>{data.scope_note}</p>
            <p>{c.scopeNote}</p>
          </details>
        </>
      )}
      {source && (
        <Rows
          base={base}
          source={source}
          page={positive(params.get('instance_row_page'))}
          change={(v) => apply({ instance_row_page: String(v) })}
          close={() => apply({ instance_source: '', instance_row_page: '' })}
        />
      )}
    </section>
  );
}
