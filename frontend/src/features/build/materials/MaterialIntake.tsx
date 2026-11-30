import { Alert, Button, Input, Modal, Select } from 'antd';
import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, uploadForm } from '../../../api/client';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { beginWorkspaceUpload } from '../../../state/workspace-guard';
import { fileProblems } from '../../home/intake';
import { useIncomingFiles } from '../../home/useIncomingFiles';
import { useLifetime } from '../shared';
import styles from '../Build.module.css';
import { c, type IntakeContext, type Organization } from './model';

interface Queued {
  file: File;
  token: string;
  state: 'pending' | 'uploading' | 'success' | 'error';
  progress: number;
  id?: string;
  error?: string;
}
interface Props {
  open: boolean;
  setOpen: (open: boolean) => void;
  organizations: Organization[];
  context: IntakeContext;
  onSaved: () => void;
}
const fingerprint = (f: File) => JSON.stringify([f.name, f.size, f.lastModified]);
const pending = (row: Queued) => row.state === 'pending' || row.state === 'error';

export default function MaterialIntake({ open, setOpen, organizations, context, onSaved }: Props) {
  const [queue, setQueue] = useState<Queued[]>([]);
  const [org, setOrg] = useState(''),
    [domain, setDomain] = useState<string>(c.defaultDomain);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [receipt, setReceipt] = useState('');
  const working = useRef(false),
    life = useLifetime();
  const remaining = queue.filter(pending).length,
    saved = queue.filter((row) => row.state === 'success').length;
  useWorkspaceGuard(remaining > 0 || busy);

  function add(files: File[], transferred = false) {
    if (working.current) return;
    const errors: string[] = [];
    const currentKeys = new Set(queue.map((row) => fingerprint(row.file)));
    const additions: Queued[] = [];
    for (const file of files) {
      const invalid = fileProblems([file], 'materials');
      if (invalid.length) {
        errors.push(...invalid);
        continue;
      }
      const key = fingerprint(file);
      if (!transferred && currentKeys.has(key)) continue;
      if (queue.length + additions.length === 40) {
        errors.push(terms.labels.home_material_limit);
        break;
      }
      currentKeys.add(key);
      additions.push({ file, token: crypto.randomUUID(), state: 'pending', progress: 0 });
    }
    if (additions.length)
      setQueue((previous) => [
        ...previous,
        ...additions.filter((a) => !previous.some((row) => row.file === a.file)),
      ]);
    setReceipt('');
    setError(errors.join(' '));
  }
  useIncomingFiles('materials', (files) => {
    const missing = [...new Set(files)].filter((file) => !queue.some((row) => row.file === file));
    if (!missing.length) {
      if (!open) setOpen(true);
      return true;
    }
    if (working.current || queue.length + missing.length > 40) {
      setError(terms.labels.home_material_limit);
      return false;
    }
    add(missing, true);
    if (!open) setOpen(true);
    return false;
  });
  function update(token: string, patch: Partial<Queued>) {
    setQueue((previous) => previous.map((row) => (row.token === token ? { ...row, ...patch } : row)));
  }
  async function upload(only?: string) {
    const todo = queue.filter((row) => pending(row) && (!only || row.token === only));
    const signal = life.current?.signal;
    if (!todo.length || working.current || !signal || signal.aborted) return;
    working.current = true;
    const finish = beginWorkspaceUpload();
    setBusy(true);
    setError('');
    setReceipt('');
    let completed = 0;
    try {
      for (const row of todo) {
        if (signal.aborted) break;
        update(row.token, { state: 'uploading', progress: 0, error: undefined });
        try {
          const body = new FormData();
          body.append('file', row.file);
          body.append('upload_token', row.token);
          body.append('domain', domain);
          body.append('org_id', org);
          for (const [name, value] of Object.entries(context)) if (value) body.append(name, value);
          const result = await uploadForm<{ id: string }>(
            '/materials/upload',
            body,
            (progress) => update(row.token, { progress }),
            signal,
          );
          if (signal.aborted) break;
          if (!result?.id) throw new Error(terms.labels.client_response_invalid);
          update(row.token, { state: 'success', progress: 100, id: result.id });
          completed++;
        } catch (reason) {
          if (signal.aborted) break;
          if (reason instanceof DOMException && reason.name === 'AbortError') {
            update(row.token, { state: 'pending', progress: 0 });
            break;
          }
          update(row.token, {
            state: 'error',
            progress: 0,
            error: reason instanceof Error ? reason.message : terms.labels.client_request_failed,
          });
          if (reason instanceof ApiError && reason.status === 401) break;
        }
      }
      if (!signal.aborted) {
        if (completed) onSaved();
        setReceipt(c.saveCount + ' ' + completed + ' / ' + todo.length + ' ' + c.fileUnit);
      }
    } finally {
      finish();
      working.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }
  const submit = busy
    ? c.processing
    : saved || queue.some((row) => row.state === 'error')
      ? c.resume
      : c.submit;
  if (!open) return null;
  return (
    <Modal
      title={c.uploadTitle}
      open={open}
      closable={!busy}
      keyboard={!busy}
      mask={{ closable: !busy }}
      onCancel={() => {
        if (!busy) setOpen(false);
      }}
      footer={
        <div className={styles.actions}>
          <Button disabled={busy} onClick={() => setOpen(false)}>
            {saved ? c.done : terms.actions.cancel}
          </Button>
          <Button
            type="primary"
            data-material-submit
            loading={busy}
            disabled={!remaining || busy}
            onClick={() => void upload()}
          >
            {submit}
            {remaining ? ' ' + remaining + ' ' + c.fileUnit : ''}
          </Button>
        </div>
      }
    >
      <div className={styles.stack}>
        <p>
          {c.firstRead} {c.ocr}
        </p>
        <label
          className={styles.intake}
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault();
            add(Array.from(event.dataTransfer.files));
          }}
        >
          {c.choose}
          <input
            type="file"
            multiple
            accept=".txt,.md,.csv,.pdf,.docx,.html,.htm"
            disabled={busy}
            aria-label={c.choose}
            onChange={(e) => {
              add(Array.from(e.target.files ?? []));
              e.target.value = '';
            }}
          />
        </label>
        <p className={styles.muted}>
          {terms.labels.home_material_formats} {terms.labels.home_material_limit}
        </p>
        <label className={styles.field}>
          {c.organization}
          <Select
            aria-label={c.organization}
            value={org}
            onChange={setOrg}
            disabled={busy}
            options={[
              { value: '', label: c.unknownOrg },
              ...organizations.map((row) => ({ value: row.id, label: row.title })),
            ]}
          />
        </label>
        <label className={styles.field}>
          {c.domain}
          <Input
            aria-label={c.domain}
            value={domain}
            disabled={busy}
            onChange={(e) => setDomain(e.target.value)}
          />
        </label>
        {error && <Alert role="alert" type="error" title={error} />}
        {!!queue.length && (
          <>
            <div className={styles.actions}>
              <span>
                {queue.length} {c.fileUnit} · {c.saved} {saved} · {c.failed}{' '}
                {queue.filter((row) => row.state === 'error').length}
              </span>
              {!!saved && (
                <Button
                  disabled={busy}
                  onClick={() => setQueue((prev) => prev.filter((row) => row.state !== 'success'))}
                >
                  {c.removeSaved}
                </Button>
              )}
            </div>
            <ul className={styles['item-list']}>
              {queue.map((row) => (
                <li key={row.token} data-material-queued>
                  <strong>{row.file.name}</strong>
                  <div className={styles.actions}>
                    {row.state === 'pending' && (
                      <span>
                        {(row.file.size / 1024).toFixed(1)} KB · {c.pending}
                      </span>
                    )}
                    {row.state === 'uploading' && (
                      <>
                        <span role="status">{row.progress >= 95 ? c.reading : c.uploading}</span>
                        <progress aria-label={c.uploading} value={row.progress} max={100} />
                      </>
                    )}
                    {row.state === 'success' && row.id && (
                      <Link to={'/materials/' + encodeURIComponent(row.id)}>{c.view}</Link>
                    )}
                    {row.state === 'error' && (
                      <>
                        <span role="alert">{row.error}</span>
                        <Button aria-label={c.retry} disabled={busy} onClick={() => void upload(row.token)}>
                          {c.retry}
                        </Button>
                      </>
                    )}
                    {row.state !== 'success' && (
                      <Button
                        disabled={busy}
                        aria-label={c.remove + ' ' + row.file.name}
                        onClick={() => setQueue((prev) => prev.filter((r) => r.token !== row.token))}
                      >
                        {c.remove}
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
        {receipt && <p role="status">{receipt}</p>}
      </div>
    </Modal>
  );
}
