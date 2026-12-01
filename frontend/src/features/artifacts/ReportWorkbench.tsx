import { useEffect, useState } from 'react';
import { Alert, Button, Input, Popconfirm, Select, Table } from 'antd';
import { apiBlob } from '../../api/client';
import type { ArtifactDetail } from '../../api/generated/types';
import { c, useWorkAction } from '../build/workbenches/shared';
import { FeedbackForm } from '../analysis/Feedback';
import s from '../build/Build.module.css';
import styles from './Reports.module.css';

type Format = 'html' | 'docx' | 'xlsx' | 'md';
const status: Record<string, string> = { draft: c.r9_draft, final: c.r9_final, archived: c.r9_archived };
export default function ReportWorkbench({
  report,
  download,
  refresh,
}: {
  report: ArtifactDetail;
  download: (format: Format, version?: number) => Promise<void>;
  refresh: () => void;
}) {
  const [mode, setMode] = useState<'' | 'html' | 'md' | 'xlsx'>(''),
    [url, setUrl] = useState(''),
    [raw, setRaw] = useState(''),
    [error, setError] = useState('');
  const [which, setWhich] = useState(''),
    [title, setTitle] = useState(''),
    [text, setText] = useState(''),
    [edit, setEdit] = useState(false),
    op = useWorkAction();
  const id = report.id,
    version = report.current_version,
    base = { artifact_id: id, expected_version: version };
  const available = report.files?.map((x) => x.format) || [],
    chosen = report.spec.blocks.find((b) => b.id === which);
  const writable = report.can_edit && report.status === 'draft';
  useEffect(() => {
    const controller = new AbortController();
    let object = '';
    setUrl('');
    setRaw('');
    setError('');
    if (mode === 'html' || mode === 'md') {
      void apiBlob('/v2/artifacts/' + encodeURIComponent(id) + '/versions/' + version + '/files/' + mode, {
        signal: controller.signal,
      })
        .then(async (result) => {
          if (controller.signal.aborted) return;
          if (mode === 'html') {
            object = URL.createObjectURL(result);
            setUrl(object);
          } else {
            const value = await result.text();
            if (!controller.signal.aborted) setRaw(value);
          }
        })
        .catch((e) => {
          if (!controller.signal.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
        });
    }
    return () => {
      controller.abort();
      if (object) URL.revokeObjectURL(object);
    };
  }, [mode, id, version]);
  function action(name: string, extra: Record<string, unknown> = {}) {
    void op.run(name, { ...base, ...extra }, () => {
      setEdit(false);
      setWhich('');
      refresh();
    });
  }
  const tables = report.spec.blocks.filter((b) => b.columns?.length);
  return (
    <>
      <section className={s.card}>
        <h2>{c.r9_report_options}</h2>
        <p>
          {status[report.status || 'draft']} · {report.visibility === 'org' ? c.r9_org : c.r9_private}
        </p>
        {report.source_conversation_erased && <Alert type="info" title={c.r12_frozen_after_erasure} />}
        {op.feedback}
        {error && <Alert type="error" title={error} />}
        <div className={s.actions}>
          {available.includes('xlsx') && (
            <Button onClick={() => void download('xlsx')}>{c.r9_download_xlsx}</Button>
          )}
          {available.includes('md') && (
            <Button onClick={() => void download('md')}>{c.r9_download_md}</Button>
          )}
          <Button onClick={() => setMode(mode === 'html' ? '' : 'html')}>{c.r9_preview_html}</Button>
          {available.includes('xlsx') && (
            <Button onClick={() => setMode(mode === 'xlsx' ? '' : 'xlsx')}>{c.r9_preview_sheet}</Button>
          )}
          {available.includes('md') && (
            <Button onClick={() => setMode(mode === 'md' ? '' : 'md')}>{c.r9_preview_md}</Button>
          )}
          {writable && (
            <>
              <Button onClick={() => setEdit(!edit)}>{c.r9_edit}</Button>
              <Popconfirm
                title={c.r9_finalize}
                okText={c.r9_commit}
                onConfirm={() => action('artifact.finalize')}
              >
                <Button autoInsertSpace={false}>{c.r9_finalize}</Button>
              </Popconfirm>
            </>
          )}
          {report.can_share && (
            <Popconfirm
              title={c.r9_scope_note}
              okText={c.r9_commit}
              onConfirm={() => action('artifact.share')}
            >
              <Button autoInsertSpace={false}>{c.r9_share}</Button>
            </Popconfirm>
          )}
          {report.can_edit && report.status !== 'archived' && (
            <Popconfirm
              title={c.r9_archive}
              okText={c.r9_commit}
              onConfirm={() => action('artifact.archive')}
            >
              <Button autoInsertSpace={false}>{c.r9_archive}</Button>
            </Popconfirm>
          )}
        </div>
        {edit && writable && (
          <>
            <label>
              {c.r9_block}
              <Select
                aria-label={c.r9_block}
                value={which}
                options={[
                  { value: '', label: c.r9_add },
                  ...report.spec.blocks.map((b) => ({ value: b.id || '', label: b.title || c.r9_body })),
                ]}
                onChange={(v) => {
                  setWhich(v);
                  const b = report.spec.blocks.find((x) => x.id === v);
                  setTitle(b?.title || '');
                  setText(b?.text || '');
                }}
              />
            </label>
            <label>
              {c.r9_title}
              <Input value={title} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <label>
              {c.r9_body}
              <Input.TextArea value={text} onChange={(e) => setText(e.target.value)} />
            </label>
            <Button
              disabled={!text.trim() && !title.trim()}
              loading={op.busy}
              onClick={() =>
                action(which ? 'artifact.update_block' : 'artifact.add_blocks', {
                  ...(which ? { block_id: which } : {}),
                  title,
                  text,
                  citations: chosen?.citations?.length
                    ? chosen.citations
                    : Object.keys(report.spec.citations),
                })
              }
            >
              {c.r9_save}
            </Button>
            {which && (
              <Button disabled={op.busy} onClick={() => action('artifact.remove_block', { block_id: which })}>
                {c.r9_remove}
              </Button>
            )}
          </>
        )}
        {mode === 'html' && url && (
          <iframe className={styles['preview-frame']} title={c.r9_preview_html} sandbox="" src={url} />
        )}
        {mode === 'md' && raw && <pre>{raw}</pre>}
        {mode === 'xlsx' &&
          tables.map((b) => (
            <section key={b.id}>
              <h3>{b.title}</h3>
              <Table
                size="small"
                scroll={{ x: true }}
                pagination={{ pageSize: 20 }}
                rowKey={(_, i) => String(i)}
                dataSource={b.rows}
                columns={b.columns?.map((title, i) => ({
                  title,
                  key: title,
                  render: (_: unknown, row: unknown[]) => String(row[i] ?? '—'),
                }))}
              />
            </section>
          ))}
      </section>
      <FeedbackForm source={{ artifact_id: id }} />
    </>
  );
}
