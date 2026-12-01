import { Alert, Button, Checkbox, Input, Select, Table, Tabs } from 'antd';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ConfirmCard, FoldRow, PageHeader, PageLayout, StatusTag } from '../../../ui';
import { terms } from '../../../i18n/zh-CN';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { useSessionStore } from '../../../state/session';
import { ResourceState } from '../../admin/shared';
import { c, invoke, useRead } from '../../ontology/objects/model';
import { useBuildIdentity, useLifetime } from '../shared';
import layout from '../Build.module.css';

type Field = {
  column: string;
  name: string;
  state: 'pending' | 'confirmed' | 'excluded' | 'restricted';
  transform: string;
  standard_title: string | null;
  reason: string;
};
type Option = { id: string; title: string; reasons: string[]; warnings: string[] };
type Profile = {
  id: string;
  title: string;
  status: string;
  version: number;
  sheets: string[];
  sheet: string;
  grain: string;
  grain_confirmed: boolean;
  rows: number;
  columns: Field[];
  suggestions: { column: string; candidates: Option[] }[];
};
const states = {
  pending: c.r6_pending_field,
  confirmed: c.r6_mapped_field,
  excluded: c.r6_ignore_field,
  restricted: terms.assetRecords.restricted,
};
type Next = (name: string, body: object) => Promise<void>;
function ColumnEditor({
  field,
  info,
  save,
  close,
}: {
  field: Field;
  info: Profile;
  save: Next;
  close: () => void;
}) {
  const [standard, setStandard] = useState<string>(),
    [reason, setReason] = useState(field.reason || ''),
    [transform, setTransform] = useState(field.transform || 'identity'),
    [q, setQ] = useState('');
  const results = useRead<{ items: Option[] }>('dataset.field_candidates', {
    entity_id: info.id,
    sheet: info.sheet,
    column: field.column,
    q,
  });
  const suggested = info.suggestions.find((v) => v.column === field.column)?.candidates || [];
  const options = Array.from(
    new Map([...suggested, ...(results.data?.items || [])].map((v) => [v.id, v])).values(),
  );
  const chosen = options.find((v) => v.id === standard);
  useWorkspaceGuard(Boolean(standard) || reason !== (field.reason || ''));
  const changes = { column: field.column, reason: reason.trim(), transform };
  return (
    <section className={layout.card}>
      <h3>{field.name}</h3>
      {field.standard_title && (
        <p>
          {c.r6_mapped_field} · {field.standard_title}
        </p>
      )}
      <div className={layout.stack}>
        <Input.Search aria-label={c.r6_search_standard} placeholder={c.r6_search_standard} onSearch={setQ} />
        {results.error && <Alert type="error" title={results.error.message} />}
        <Select
          aria-label={c.r6_standard_name}
          value={standard}
          placeholder={c.r6_standard_name}
          onChange={setStandard}
          options={options.map((o) => ({ value: o.id, label: o.title }))}
        />
        {chosen && <p>{[...chosen.reasons, ...chosen.warnings].join(' · ')}</p>}
        <Select
          aria-label={c.r6_transform}
          value={transform}
          onChange={setTransform}
          options={Object.entries({
            identity: c.r6_keep,
            trim: c.r6_trim,
            scale10000: c.r6_to_yuan,
            'scale0.0001': c.r6_to_wan,
          }).map(([value, label]) => ({ value, label }))}
        />
        <label>
          {c.r6_mapping_reason}
          <Input.TextArea maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <div className={layout.actions}>
          <Button
            type="primary"
            disabled={!standard || !reason.trim()}
            onClick={() =>
              void save('confirm_column', { ...changes, standard_id: standard, state: 'confirmed' })
            }
          >
            {c.r6_confirm_field}
          </Button>
          <Button
            disabled={!reason.trim()}
            onClick={() => void save('confirm_column', { ...changes, state: 'excluded' })}
          >
            {c.r6_ignore_field}
          </Button>
          {field.state !== 'pending' && (
            <Button
              disabled={!reason.trim()}
              onClick={() => void save('confirm_column', { ...changes, state: 'pending' })}
            >
              {c.r6_pending_field}
            </Button>
          )}
          <Button onClick={close}>{c.r6_close}</Button>
        </div>
      </div>
    </section>
  );
}
function Ledger({ id }: { id: string }) {
  const [sheet, setSheet] = useState(''),
    [tab, setTab] = useState('pending'),
    [edit, setEdit] = useState<Field>(),
    [grain, setGrain] = useState<string>();
  const [offset, setOffset] = useState(0),
    [showRows, setShowRows] = useState(false),
    [operation, setOperation] = useState(''),
    [error, setError] = useState(''),
    [confirm, setConfirm] = useState(false),
    [ack, setAck] = useState(false),
    [saved, setSaved] = useState(false);
  const busy = !!operation;
  const life = useLifetime(),
    canEdit = useSessionStore(
      (st) => st.permission_keys.includes('build.edit') && !st.session?.workspace.readonly,
    );
  const read = useRead<Profile>('dataset.profile', { entity_id: id, sheet });
  const info = read.data;
  const raw = useRead<{ items: { row: number; values: Record<string, string | number | null> }[] }>(
    'dataset.rows',
    { entity_id: id, sheet, offset, limit: 12 },
    showRows,
  );
  useWorkspaceGuard(grain !== undefined && grain !== info?.grain);
  async function save(name: string, args: object) {
    if (busy || !info) return;
    setOperation(name);
    setError('');
    setSaved(false);
    const signal = life.current?.signal;
    try {
      await invoke(
        'dataset.' + name,
        { entity_id: id, sheet: info.sheet, version: info.version, ...args },
        signal,
      );
      if (!signal?.aborted) {
        setConfirm(false);
        setEdit(undefined);
        setGrain(undefined);
        await read.refetch();
        setSaved(true);
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setOperation('');
    }
  }
  const columns = info?.columns.filter((f) => tab === 'all' || f.state === tab) || [];
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={info?.title || c.r6_ledger_hub}
          back={{ href: '/build/ledgers', label: c.r6_ledger_hub }}
          status={info && <StatusTag status={info.status} />}
          extra={<Link to={'/datasets/' + encodeURIComponent(id)}>{c.r6_ledger_original}</Link>}
        />
      }
    >
      {read.error || !info ? (
        <ResourceState error={read.error?.message} reload={() => void read.refetch()} />
      ) : (
        <>
          {error && <Alert role="alert" type="error" title={error} />}{' '}
          {saved && <Alert role="status" type="success" title={c.r6_ledger_saved} />}
          <section className={layout.card}>
            <h2>{c.r6_profile}</h2>
            <div className={layout.actions}>
              <Select
                value={info.sheet}
                aria-label={c.r6_sheet}
                onChange={(v) => {
                  setSheet(v);
                  setOffset(0);
                  setShowRows(false);
                  setEdit(undefined);
                  setGrain(undefined);
                }}
                options={info.sheets.map((v) => ({ value: v, label: v }))}
              />
              <span>
                {info.rows} {c.r6_row_unit}
              </span>
            </div>
            <label>
              {c.r6_grain}
              <Input
                disabled={!canEdit}
                maxLength={250}
                value={grain ?? info.grain}
                onChange={(e) => setGrain(e.target.value)}
              />
            </label>
            {canEdit && (
              <Button
                aria-label={c.r6_save_grain}
                loading={operation === 'confirm_grain'}
                disabled={busy || !(grain ?? info.grain)?.trim()}
                onClick={() => void save('confirm_grain', { grain: grain ?? info.grain })}
              >
                {c.r6_save_grain}
              </Button>
            )}
          </section>
          <section className={layout.card}>
            <h2>{c.r6_columns}</h2>
            <Tabs
              activeKey={tab}
              onChange={setTab}
              items={[
                ...Object.entries(states)
                  .filter(([v]) => v !== 'restricted' || info.columns.some((f) => f.state === v))
                  .map(([v, t]) => ({
                    key: v,
                    label: t + ' (' + info.columns.filter((f) => f.state === v).length + ')',
                  })),
                { key: 'all', label: c.r6_all_columns },
              ]}
            />
            {canEdit && (
              <Button
                aria-label={c.r6_run_match}
                disabled={busy}
                loading={operation === 'match_columns'}
                onClick={() => void save('match_columns', {})}
              >
                {c.r6_run_match}
              </Button>
            )}
            <Table
              dataSource={columns}
              rowKey="column"
              pagination={{ pageSize: 15, hideOnSinglePage: true }}
              columns={[
                { title: c.r6_column, dataIndex: 'name' },
                { title: c.r6_current_status, render: (_, f) => states[f.state] },
                {
                  title: c.r6_standard_name,
                  render: (_, f) =>
                    f.standard_title ||
                    info.suggestions.find((v) => v.column === f.column)?.candidates[0]?.title ||
                    c.r6_no_suggestion,
                },
                {
                  title: c.r6_edit,
                  render: (_, f) =>
                    canEdit &&
                    f.state !== 'restricted' && (
                      <Button
                        autoInsertSpace={false}
                        aria-label={c.r6_edit}
                        type="link"
                        onClick={() => setEdit(f)}
                      >
                        {c.r6_edit}
                      </Button>
                    ),
                },
              ]}
            />
            {edit && (
              <ColumnEditor
                key={edit.column}
                field={edit}
                info={info}
                save={save}
                close={() => setEdit(undefined)}
              />
            )}
          </section>
          <section className={layout.card}>
            <Button onClick={() => setShowRows(!showRows)} aria-expanded={showRows}>
              {c.r6_raw_rows}
            </Button>
            {showRows &&
              (raw.error || !raw.data ? (
                <ResourceState error={raw.error?.message} reload={() => void raw.refetch()} />
              ) : (
                <>
                  <Table
                    size="small"
                    rowKey="row"
                    dataSource={raw.data.items}
                    scroll={{ x: 'max-content' }}
                    pagination={false}
                    columns={[
                      { title: c.r6_source_number, dataIndex: 'row' },
                      ...info.columns.map((f) => ({
                        title: f.name,
                        render: (_: unknown, r: { values: Record<string, unknown> }) =>
                          String(r.values[f.name] ?? ''),
                      })),
                    ]}
                  />
                  <div className={layout.actions}>
                    <Button disabled={!offset} onClick={() => setOffset(offset - 12)}>
                      {c.r6_back_page}
                    </Button>
                    <Button disabled={offset + 12 >= info.rows} onClick={() => setOffset(offset + 12)}>
                      {c.r6_load_more}
                    </Button>
                  </div>
                </>
              ))}
          </section>
          {canEdit && info.status !== 'published' && (
            <section className={layout.card}>
              <FoldRow
                title={c.r6_publish_book}
                summary={c.r6_mapped_field + ' ' + info.columns.filter((f) => f.state === 'confirmed').length}
              >
                <Checkbox checked={ack} onChange={(e) => setAck(e.target.checked)}>
                  {c.r6_ack_columns}
                </Checkbox>
                <Button
                  type="primary"
                  disabled={!info.grain_confirmed || info.columns.some((f) => f.state === 'restricted')}
                  onClick={() => setConfirm(true)}
                >
                  {c.r6_publish_book}
                </Button>
              </FoldRow>
            </section>
          )}
          {confirm && (
            <ConfirmCard
              level="L2"
              summary={c.r6_publish_book}
              confirmLabel={c.r6_confirm_action}
              impact={c.r6_publish_impact}
              onCancel={() => setConfirm(false)}
              onConfirm={() => void save('publish', { acknowledge_unconfirmed: ack })}
              busy={busy}
            />
          )}
        </>
      )}
    </PageLayout>
  );
}
export default function LedgerPage() {
  const { id = '' } = useParams(),
    { key } = useBuildIdentity();
  return <Ledger key={key + id} id={id} />;
}
