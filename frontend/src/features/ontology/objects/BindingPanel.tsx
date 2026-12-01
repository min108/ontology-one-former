import { Alert, Button, Input, Modal, Select, Table } from 'antd';
import { useState } from 'react';
import { StatusTag, FoldRow } from '../../../ui';
import { useSessionStore } from '../../../state/session';
import { useLifetime } from '../../build/shared';
import styles from '../../build/Build.module.css';
import { c, invoke, useRead, type Binding, type ObjectSchema, type Source } from './model';

type Derived = {
  key_columns: string[];
  property_map: { property: string; column: string }[];
  ambiguous: Record<string, string[]>;
};
type Phase = 'validate' | 'submit' | 'publish' | 'return';
const phaseNames = {
  validate: c.r5_validate,
  submit: c.r5_submit,
  publish: c.r5_publish,
  return: c.r5_return,
};
export function BindingPanel({
  schema,
  reload,
  selectedId,
}: {
  schema: ObjectSchema;
  reload: () => void;
  selectedId?: string;
}) {
  const session = useSessionStore((s) => s.session);
  const write = Boolean(session?.permissions.can_edit && !session?.workspace.readonly);
  const review = Boolean(session?.permissions.can_review && !session?.workspace.readonly);
  const [open, setOpen] = useState(false),
    [selected, setSelected] = useState(''),
    [keys, setKeys] = useState<string[]>([]),
    [columns, setColumns] = useState<Record<string, string>>({}),
    [phase, setPhase] = useState<Phase>(),
    [current, setCurrent] = useState<Binding>(),
    [reason, setReason] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const life = useLifetime();
  const list = useRead<{ items: Source[] }>('binding.sources', { object_type: schema.id }, open && write);
  const source = list.data?.items.find((row) => JSON.stringify([row.source_id, row.sheet_name]) === selected);
  const body = {
    object_type: schema.id,
    source_id: source?.source_id,
    source_kind: source?.source_kind,
    sheet_name: source?.sheet_name,
  };
  const preview = useRead<Derived>('binding.derive', body, open && Boolean(source));
  function begin(row: Binding, action: Phase) {
    setCurrent(row);
    setPhase(action);
    setReason('');
    setError('');
  }
  const existing = schema.bindings.find(
    (b) => b.source_id === source?.source_id && b.sheet_name === source?.sheet_name,
  );
  async function run() {
    if (busy) return;
    const signal = life.current?.signal;
    setBusy(true);
    setError('');
    try {
      if (open && source && preview.data) {
        await invoke(
          'binding.save_draft',
          { ...body, ...(existing && { version: existing.version }), key_properties: keys, columns },
          signal,
        );
      } else if (current && phase) {
        const id = phase === 'publish' || phase === 'return' ? 'binding.decide' : 'binding.' + phase;
        await invoke(
          id,
          {
            binding_id: current.id,
            version: current.version,
            ...(phase !== 'validate' && { reason }),
            ...((phase === 'publish' || phase === 'return') && { decision: phase }),
          },
          signal,
        );
      } else {
        return;
      }
      if (!signal?.aborted) {
        setOpen(false);
        setPhase(undefined);
        reload();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  const bindings = selectedId ? schema.bindings.filter((b) => b.id === selectedId) : schema.bindings;
  const props = new Map(schema.properties.map((p) => [p.key, p.name]));
  return (
    <section className={styles.card}>
      <h2>{c.r5_object_sources}</h2>
      {bindings.length === 0 && <p>{c.r5_no_binding}</p>}
      {bindings.map((b) => (
        <article key={b.id} className={styles.stack}>
          <div className={styles.actions}>
            <strong>{b.sheet_name || b.source_id}</strong>
            <StatusTag status={b.status} />
          </div>
          <p>
            {c.r5_key} · {b.key_columns.map((k) => props.get(k) || k).join('、')}
          </p>
          {b.validated && (
            <FoldRow title={c.r5_checks} summary={b.validated.passed ? c.r5_valid : c.r5_invalid}>
              <p>
                {c.r5_scan} {b.validated.scanned_rows} · {c.r5_duplicates} {b.validated.duplicates} ·{' '}
                {c.r5_missing_keys} {b.validated.missing_keys}
              </p>
              <Table
                pagination={false}
                size="small"
                rowKey="key"
                dataSource={Object.entries(b.validated.properties).map(([key, v]) => ({ key, ...v }))}
                columns={[
                  {
                    title: c.r5_object_property,
                    dataIndex: 'key',
                    render: (key: string) => props.get(key) || key,
                  },
                  { title: c.r5_nulls, dataIndex: 'nulls' },
                  { title: c.r5_converted, dataIndex: 'converted' },
                ]}
              />
            </FoldRow>
          )}
          <div className={styles.actions}>
            {write && ['draft', 'returned', 'invalid'].includes(b.status) && (
              <Button onClick={() => begin(b, 'validate')}>{c.r5_validate}</Button>
            )}
            {write && ['draft', 'returned'].includes(b.status) && b.validated?.passed && (
              <Button onClick={() => begin(b, 'submit')}>{c.r5_submit}</Button>
            )}
            {review &&
              b.status === 'review' &&
              (['publish', 'return'] as const).map((action) => (
                <Button key={action} onClick={() => begin(b, action)}>
                  {phaseNames[action]}
                </Button>
              ))}
          </div>
        </article>
      ))}
      {write && !selectedId && (
        <Button
          type="primary"
          onClick={() => {
            setSelected('');
            setColumns({});
            setKeys(schema.identity);
            setError('');
            setOpen(true);
          }}
        >
          {c.r5_bind}
        </Button>
      )}
      <Modal
        open={open || Boolean(phase)}
        title={open ? c.r5_bind : phase ? phaseNames[phase] : ''}
        onCancel={() => {
          if (!busy) {
            setOpen(false);
            setPhase(undefined);
          }
        }}
        onOk={() => void run()}
        confirmLoading={busy}
        okText={open ? c.r5_save : c.r5_confirm}
        cancelText={c.r4bl_cancel}
        okButtonProps={{
          disabled: open
            ? !keys.length || !preview.data || Object.keys(preview.data.ambiguous).some((k) => !columns[k])
            : phase !== 'validate' && !reason.trim(),
        }}
      >
        <div className={styles.stack}>
          {(error || list.error || preview.error) && (
            <Alert type="error" role="alert" title={error || list.error?.message || preview.error?.message} />
          )}
          {open && (
            <>
              <Select
                aria-label={c.r5_select_source}
                placeholder={c.r5_select_source}
                loading={list.isFetching}
                value={selected || undefined}
                onChange={(k) => {
                  setSelected(k);
                  setColumns({});
                  setKeys(schema.identity);
                }}
                options={list.data?.items.map((s) => ({
                  value: JSON.stringify([s.source_id, s.sheet_name]),
                  label: [s.title, s.sheet_name].filter(Boolean).join(' · '),
                }))}
              />
              {list.isSuccess && !list.data.items.length && <p>{c.r5_no_sources}</p>}
              {preview.data && (
                <>
                  <Table
                    pagination={false}
                    size="small"
                    rowKey="property"
                    dataSource={preview.data.property_map}
                    columns={[
                      {
                        title: c.r5_object_property,
                        dataIndex: 'property',
                        render: (k: string) => props.get(k),
                      },
                      { title: c.r5_source_column, dataIndex: 'column' },
                    ]}
                  />
                  {Object.entries(preview.data.ambiguous).map(([k, options]) => (
                    <label key={k}>
                      {props.get(k)}
                      <Select
                        aria-label={props.get(k)}
                        options={options.map((v) => ({ label: v, value: v }))}
                        value={columns[k]}
                        onChange={(v) => setColumns({ ...columns, [k]: v })}
                      />
                    </label>
                  ))}
                  <label>
                    {c.r5_choose_key}
                    <Select
                      aria-label={c.r5_choose_key}
                      mode="multiple"
                      value={keys}
                      onChange={setKeys}
                      options={[
                        ...preview.data.property_map.map((p) => p.property),
                        ...Object.keys(preview.data.ambiguous),
                      ].map((k) => ({ value: k, label: props.get(k) }))}
                    />
                  </label>
                </>
              )}
            </>
          )}
          {phase && phase !== 'validate' && (
            <label>
              {c.r5_why}
              <Input.TextArea maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          )}
        </div>
      </Modal>
    </section>
  );
}
