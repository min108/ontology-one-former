import { Alert, Button, Input, Modal } from 'antd';
import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, uploadForm } from '../../../api/client';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { beginWorkspaceUpload } from '../../../state/workspace-guard';
import { ResourceState, useResource } from '../../admin/shared';
import { fileProblems } from '../../home/intake';
import { useIncomingFiles } from '../../home/useIncomingFiles';
import { useLifetime } from '../shared';
import type { IntakeContext, Organization } from '../materials/model';
import styles from '../Build.module.css';
import { c, formatted, type Ledger, type PriorBatch } from './model';

interface Entry {
  token: string;
  file: File;
  title: string;
  org: string;
  start: string;
  rows: string;
  state: 'pending' | 'uploading' | 'success' | 'error';
  progress: number;
  error?: string;
  entity?: Ledger;
}
interface Props {
  open?: boolean;
  onClose: () => void;
  onUploaded: (first: Ledger, all: Ledger[]) => void;
  onSaved?: () => void;
  previous?: PriorBatch;
  context?: IntakeContext;
}
const waiting = (row: Entry) => row.state === 'pending' || row.state === 'error';
const sameFile = (a: File, b: File) =>
  a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;

export default function DatasetIntake({
  open = true,
  onClose,
  onUploaded,
  onSaved,
  previous,
  context,
}: Props) {
  const [queue, setQueue] = useState<Entry[]>([]),
    [defaultOrg, setOrg] = useState(previous?.org_id || '');
  const [group] = useState(() => crypto.randomUUID());
  const [error, setError] = useState(''),
    [busy, setBusy] = useState(false);
  const working = useRef(false),
    life = useLifetime();
  const organizations = useResource<{ items: Organization[] }>(
    '/entities?kind=organization&page_size=100',
    open,
  );
  const saved = queue.flatMap((row) => (row.entity ? [row.entity] : []));
  const pending = queue.filter(waiting);
  useWorkspaceGuard(pending.length > 0 || busy);

  function change(token: string, values: Partial<Entry>) {
    setQueue((items) => items.map((row) => (row.token === token ? { ...row, ...values } : row)));
  }
  function add(files: File[], transferred = false) {
    if (working.current) return;
    const selected = [...new Set(files)].filter(
      (file) => !queue.some((row) => (transferred ? row.file === file : sameFile(row.file, file))),
    );
    if (!selected.length) return;
    if (previous && selected.length > 1) {
      setError(c.oneFile);
      return;
    }
    if (!previous && queue.length + selected.length > 20) {
      setError(terms.labels.home_dataset_limit);
      return;
    }
    const errors = fileProblems(selected, 'datasets');
    if (errors.length) {
      setError(errors.join(' '));
      return;
    }
    const entries = selected.map((file): Entry => ({
      file,
      token: crypto.randomUUID(),
      title: file.name.replace(/\.[^.]+$/, ''),
      org: previous?.org_id || defaultOrg,
      start: '',
      rows: '',
      state: 'pending',
      progress: 0,
    }));
    setQueue((current) =>
      previous
        ? entries
        : [...current, ...entries.filter((entry) => !current.some((row) => row.file === entry.file))],
    );
    setError('');
  }
  useIncomingFiles(
    'datasets',
    (files) => {
      const missing = [...new Set(files)].filter((file) => !queue.some((row) => row.file === file));
      if (!missing.length) return true;
      if (queue.length + missing.length > 20) {
        setError(terms.labels.home_dataset_limit);
        return false;
      }
      add(missing, true);
      return false;
    },
    !previous && open,
  );

  async function upload(only?: string) {
    const todo = pending.filter((row) => !only || row.token === only);
    const signal = life.current?.signal;
    if (!todo.length || working.current || !signal || signal.aborted) return;
    working.current = true;
    setBusy(true);
    setError('');
    const finish = beginWorkspaceUpload();
    let received = 0;
    try {
      for (const row of todo) {
        if (signal.aborted) break;
        const invalid = !row.org
          ? c.missingOrg
          : (row.start && !/^[1-9]\d*$/.test(row.start)) || (row.rows && !/^[1-6]$/.test(row.rows))
            ? c.invalidHeaders
            : '';
        if (invalid) {
          change(row.token, { state: 'error', error: invalid });
          continue;
        }
        const body = new FormData();
        body.append('file', row.file);
        for (const [name, value] of Object.entries({
          org_id: row.org,
          title: row.title,
          import_group_id: group,
          import_item_id: row.token,
          previous_id: previous?.id,
          header_start: row.start,
          header_rows: row.rows,
          ...context,
        }))
          if (value) body.append(name, value);
        change(row.token, { state: 'uploading', progress: 0, error: undefined });
        try {
          const result = await uploadForm<{ entity: Ledger }>(
            '/datasets/upload',
            body,
            (progress) => change(row.token, { progress }),
            signal,
          );
          if (signal.aborted) break;
          if (!result.entity?.id) throw new Error(terms.labels.client_response_invalid);
          change(row.token, { state: 'success', progress: 100, entity: result.entity });
          received++;
        } catch (reason) {
          if (signal.aborted) break;
          change(row.token, {
            state: 'error',
            error:
              reason instanceof ApiError || reason instanceof Error
                ? reason.message
                : terms.labels.client_response_invalid,
          });
        }
      }
    } finally {
      finish();
      working.current = false;
      if (!signal.aborted) {
        setBusy(false);
        if (received) onSaved?.();
      }
    }
  }
  function finish() {
    if (working.current) return;
    if (saved.length && !pending.length) {
      const [first] = saved;
      if (first) onUploaded(first, saved);
      setQueue([]);
    } else onClose();
  }
  if (!open) return null;
  const options = (
    <>
      <option value="">{c.chooseOrg}</option>
      {organizations.data?.items.map((o) => (
        <option key={o.id} value={o.id}>
          {o.title}
        </option>
      ))}
    </>
  );
  const submit = saved.length ? c.continue : queue.length > 1 ? c.submitAll : c.intake;
  return (
    <Modal
      open
      title={previous ? c.nextBatch : c.intake}
      onCancel={finish}
      keyboard={!busy}
      closable={!busy}
      mask={{ closable: !busy }}
      footer={
        <div className={styles.actions}>
          <Button disabled={busy} onClick={finish}>
            {saved.length && !pending.length ? c.finish : c.cancel}
          </Button>
          <Button
            type="primary"
            data-dataset-submit
            aria-label={submit}
            disabled={busy || !pending.length}
            loading={busy}
            onClick={() => void upload()}
          >
            {submit}
          </Button>
        </div>
      }
    >
      <div className={styles.stack}>
        {previous && (
          <p>
            {c.previous} · {previous.title}
          </p>
        )}
        {(context?.project_id || context?.matter_id || context?.task_id) && <p>{c.context}</p>}
        <p>{c.preserve}</p>
        <div className={styles.actions}>
          <label className={styles.field}>
            {c.defaultOrg}
            <select
              aria-label={c.defaultOrg}
              value={defaultOrg}
              onChange={(e) => setOrg(e.target.value)}
              disabled={busy || !!previous}
            >
              {options}
            </select>
          </label>
          <Button
            disabled={busy || !defaultOrg || !pending.length}
            onClick={() =>
              setQueue((items) => items.map((row) => (waiting(row) ? { ...row, org: defaultOrg } : row)))
            }
          >
            {c.applyOrg}
          </Button>
        </div>
        {organizations.error && <ResourceState error={organizations.error} reload={organizations.reload} />}
        <label
          className={styles.intake}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            add(Array.from(e.dataTransfer.files));
          }}
        >
          {previous ? c.pickNext : c.pick}
          <input
            type="file"
            aria-label={c.pick}
            accept=".xlsx,.csv"
            multiple={!previous}
            disabled={busy}
            onChange={(e) => {
              add(Array.from(e.target.files || []));
              e.target.value = '';
            }}
          />
        </label>
        <p className={styles.muted}>{terms.labels.home_dataset_limit}</p>
        {error && <Alert role="alert" type="error" title={error} />}
        {queue.length > 0 && (
          <p role="status">
            {c.done} {saved.length} · {c.pending} {pending.length}
          </p>
        )}
        {queue.map((row) => (
          <section key={row.token} data-dataset-queued className={styles.card}>
            <h3>{row.file.name}</h3>
            <p>
              {formatted(Math.ceil(row.file.size / 1024))} KB{' '}
              {row.entity && (
                <>
                  {' '}
                  · {formatted(row.entity.payload.row_count)} {c.rows} ·{' '}
                  {row.entity.payload.sheet_names.length} {c.sheets}
                </>
              )}
            </p>
            {row.state === 'success' && row.entity ? (
              <Link to={'/datasets/' + encodeURIComponent(row.entity.id)}>{c.original}</Link>
            ) : (
              <>
                <label className={styles.field}>
                  {c.fileName}
                  <Input
                    value={row.title}
                    disabled={busy}
                    onChange={(e) => change(row.token, { title: e.target.value })}
                  />
                </label>
                <label className={styles.field}>
                  {c.org}
                  <select
                    aria-label={c.org}
                    value={row.org}
                    disabled={busy || !!previous}
                    onChange={(e) => change(row.token, { org: e.target.value })}
                  >
                    {options}
                  </select>
                </label>
                <details>
                  <summary>{c.headerSettings}</summary>
                  <label className={styles.field}>
                    {c.headerStart}
                    <Input
                      type="number"
                      min={1}
                      value={row.start}
                      placeholder={c.auto}
                      disabled={busy}
                      onChange={(e) => change(row.token, { start: e.target.value })}
                    />
                  </label>
                  <label className={styles.field}>
                    {c.headerSize}
                    <Input
                      type="number"
                      min={1}
                      max={6}
                      value={row.rows}
                      placeholder={c.auto}
                      disabled={busy}
                      onChange={(e) => change(row.token, { rows: e.target.value })}
                    />
                  </label>
                </details>
                {row.state === 'uploading' && (
                  <p role="status">
                    {row.progress >= 95 ? c.processing : c.uploading}{' '}
                    <progress aria-label={c.uploading} max={100} value={row.progress} />
                  </p>
                )}
                <div className={styles.actions}>
                  {row.error && (
                    <>
                      <span role="alert">{row.error}</span>
                      <Button disabled={busy} onClick={() => void upload(row.token)}>
                        {c.retry}
                      </Button>
                    </>
                  )}
                  <Button
                    aria-label={c.remove + ' ' + row.file.name}
                    disabled={busy}
                    onClick={() => setQueue((items) => items.filter((item) => item.token !== row.token))}
                  >
                    {c.remove}
                  </Button>
                </div>
              </>
            )}
          </section>
        ))}
        <p className={styles.muted}>{c.after}</p>
      </div>
    </Modal>
  );
}
