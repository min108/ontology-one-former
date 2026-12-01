import { Alert, Button, Input, InputNumber, Table } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { terms } from '../../../i18n/zh-CN';
import InterviewPage from '../workbenches/Interview';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../../../api/client';
import { useSessionStore } from '../../../state/session';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { PageHeader, PageLayout, FoldRow, StatusTag } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import { useIncomingFiles } from '../../home/useIncomingFiles';
import { useBuildIdentity, useLifetime } from '../shared';
import { c, invoke, useRead } from '../../ontology/objects/model';
import layout from '../Build.module.css';

type Item = { id: string; title: string; kind: string; summary: string; version: number; status: string };
export function UploadPanel({
  ledger,
  onComplete,
  contribution = false,
}: {
  ledger: boolean;
  onComplete: (id: string) => void;
  contribution?: boolean;
}) {
  const allowed = useSessionStore(
    (s) => s.permission_keys.includes('source.submit') && !s.session?.workspace.readonly,
  );
  const [files, setFiles] = useState<File[]>([]),
    [header, setHeader] = useState<number | null>(null),
    [depth, setDepth] = useState<number | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [done, setDone] = useState<{ id: string; name: string }[]>([]);
  const fileIds = useRef(new WeakMap<File, string>()),
    input = useRef<HTMLInputElement>(null),
    life = useLifetime();
  useWorkspaceGuard(files.length > 0 || busy);
  useIncomingFiles(
    ledger ? 'datasets' : 'materials',
    (received) => {
      if (files.length || busy) return false;
      setFiles(received);
      return true;
    },
    allowed,
    contribution ? '/' : ledger ? '/build/ledgers' : '/build/sources',
  );
  async function upload() {
    if (busy || !files.length || !allowed) return;
    setError('');
    setBusy(true);
    const signal = life.current?.signal;
    const completed = [];
    try {
      for (const file of files) {
        const form = new FormData();
        let token = fileIds.current.get(file);
        if (!token) {
          const bytes = crypto.getRandomValues(new Uint8Array(16));
          token = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
          fileIds.current.set(file, token);
        }
        form.append('token', token);
        form.append('file', file);
        form.append('kind', ledger ? 'dataset' : 'material');
        if (ledger && header) form.append('header_start', String(header));
        if (ledger && depth) form.append('header_rows', String(depth));
        const res = await api<{ data: { id: string } }>('/v2/sources/upload', {
          method: 'POST',
          body: form,
          signal,
        });
        if (signal?.aborted) return;
        completed.push(res.data.id);
        if (contribution) window.dispatchEvent(new Event('ontology:source-submitted'));
        setDone((prev) => [...prev, { id: res.data.id, name: file.name }]);
        setFiles((prev) => prev.filter((f) => f !== file));
      }
      if (contribution || completed.length === 1) onComplete(completed[0]);
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  if (!allowed) return null;
  return (
    <section
      className={layout.card}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        if (!busy) setFiles(Array.from(e.dataTransfer.files));
      }}
    >
      {contribution ? (
        <p>{terms.readerIntake.handoff}</p>
      ) : (
        <h2>{ledger ? c.r6_upload_ledger : c.r6_upload_doc}</h2>
      )}
      <Button disabled={busy} onClick={() => input.current?.click()}>
        {c.r2_choose_file}
      </Button>
      <input
        type="file"
        hidden
        multiple
        ref={input}
        aria-label={c.r2_choose_file}
        disabled={busy}
        accept={ledger ? '.xlsx,.csv' : '.txt,.md,.docx,.pdf,.html,.htm,.csv'}
        onChange={(e) => setFiles(Array.from(e.target.files || []))}
      />
      {!!files.length && (
        <ul>
          {files.map((f, i) => (
            <li key={f.name + i}>{f.name}</li>
          ))}
        </ul>
      )}
      {ledger && (
        <FoldRow title={c.r6_profile} summary={c.r6_columns}>
          <label>
            {c.r6_header_start}
            <InputNumber min={1} max={100} value={header} onChange={setHeader} />
          </label>
          <label>
            {c.r6_header_depth}
            <InputNumber min={1} max={10} value={depth} onChange={setDepth} />
          </label>
        </FoldRow>
      )}
      <Button type="primary" disabled={!files.length} loading={busy} onClick={() => void upload()}>
        {contribution ? terms.readerIntake.confirm : ledger ? c.r6_upload_ledger : c.r6_upload_doc}
      </Button>
      {error && <Alert role="alert" type="error" title={error} />}
      {!!done.length && (
        <ul>
          {done.map((d) => (
            <li key={d.id}>
              {contribution ? (
                d.name + ' · ' + terms.readerIntake.receivedFile
              ) : (
                <Link to={(ledger ? '/build/ledgers/' : '/build/sources/') + d.id}>{d.name}</Link>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
export function SourceDirectory({ ledger = false }: { ledger?: boolean }) {
  const { key } = useBuildIdentity();
  const [params] = useSearchParams();
  if (!ledger && params.get('tab') === 'interviews') return <InterviewPage />;
  return <Directory key={key + String(ledger)} ledger={ledger} />;
}
function Directory({ ledger }: { ledger: boolean }) {
  const [q, setQ] = useState(''),
    [offset, setOffset] = useState(0);
  const nav = useNavigate(),
    path = ledger ? '/build/ledgers' : '/build/sources';
  const result = useRead<{ items: Item[]; total: number }>('source.list', {
    kind: ledger ? 'dataset' : 'material',
    q,
    offset,
  });
  const go = (id: string) => void nav(path + '/' + encodeURIComponent(id));
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={ledger ? c.r6_ledger_hub : c.r6_source_center}
          lead={ledger ? c.r6_ledger_help : c.r6_sources_help}
          extra={
            <div className={layout.actions}>
              {!ledger && <Link to="/build/sources?tab=interviews">{c.r8_interview}</Link>}
              <Link to={ledger ? '/datasets' : '/materials'}>
                {ledger ? c.r6_ledger_original : c.r6_old_source}
              </Link>
            </div>
          }
        />
      }
    >
      <UploadPanel ledger={ledger} onComplete={go} />
      <Input.Search
        aria-label={c.r2_catalog_search}
        onSearch={(v) => {
          setQ(v);
          setOffset(0);
        }}
      />
      {result.error || !result.data ? (
        <ResourceState error={result.error?.message} reload={() => void result.refetch()} />
      ) : (
        <Table
          rowKey="id"
          dataSource={result.data.items}
          pagination={{
            current: offset / 40 + 1,
            pageSize: 40,
            total: result.data.total,
            onChange: (p) => setOffset((p - 1) * 40),
            showSizeChanger: false,
          }}
          columns={[
            {
              title: c.r6_title,
              render: (_, r) => <Link to={path + '/' + encodeURIComponent(r.id)}>{r.title}</Link>,
            },
            { title: c.r6_current_status, render: (_, r) => <StatusTag status={r.status} /> },
            { title: c.r6_summary, dataIndex: 'summary' },
          ]}
        />
      )}
    </PageLayout>
  );
}
export function SourceDetail() {
  const { id = '' } = useParams(),
    { key } = useBuildIdentity();
  return <Material key={key + id} id={id} />;
}
function Material({ id }: { id: string }) {
  const info = useRead<
    Item & { runs: { id: string; status: string; changeset_id?: string; stage_message: string }[] }
  >('source.get', { entity_id: id });
  const [page, setPage] = useState(0),
    [version, setVersion] = useState<string>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    life = useLifetime(),
    nav = useNavigate();
  const canBuild = useSessionStore(
    (s) => s.permission_keys.includes('build.edit') && !s.session?.workspace.readonly,
  );
  const src = useRead<{
    text: string;
    offset: number;
    total: number;
    source_version: string;
    locator: string;
  }>('source.read_text', { entity_id: id, offset: page * 4096, ...(version && { version }) });
  async function start() {
    if (busy) return;
    setBusy(true);
    setError('');
    const signal = life.current?.signal;
    try {
      const r = await invoke<{ id: string }>('recipe.start', { material_id: id }, signal);
      if (!signal?.aborted) await nav('/build/intake?run=' + r.id);
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={info.data?.title || c.r6_source_detail}
          back={{ href: '/build/sources', label: c.r6_source_center }}
          extra={<Link to={'/materials/' + id}>{c.r6_old_source}</Link>}
        />
      }
    >
      {info.error || !info.data ? (
        <ResourceState error={info.error?.message} reload={() => void info.refetch()} />
      ) : (
        <>
          <section className={layout.card}>
            <h2>{c.r6_source_detail}</h2>
            {src.error || !src.data ? (
              <ResourceState error={src.error?.message} reload={() => void src.refetch()} />
            ) : (
              <>
                <p className={layout['reading-text']}>{src.data.text}</p>
                <div className={layout.actions}>
                  <Button
                    disabled={!page}
                    onClick={() => {
                      setVersion(src.data?.source_version);
                      setPage(page - 1);
                    }}
                  >
                    {c.r6_back_page}
                  </Button>
                  <span>
                    {page + 1} / {Math.max(1, Math.ceil(src.data.total / 4096))}
                  </span>
                  <Button
                    disabled={(page + 1) * 4096 >= src.data.total}
                    onClick={() => {
                      setVersion(src.data?.source_version);
                      setPage(page + 1);
                    }}
                  >
                    {c.r6_load_more}
                  </Button>
                </div>
              </>
            )}
          </section>
          <section className={layout.card}>
            <h2>{c.r6_next_actions}</h2>
            {info.data.runs.map((r) => (
              <p key={r.id}>
                <Link
                  to={r.changeset_id ? '/build/changesets/' + r.changeset_id : '/build/intake?run=' + r.id}
                >
                  {r.stage_message}
                </Link>
              </p>
            ))}
            {canBuild && (
              <Button type="primary" loading={busy} onClick={() => void start()}>
                {c.r6_continue_recipe}
              </Button>
            )}
            {error && <Alert type="error" role="alert" title={error} />}
          </section>
        </>
      )}
    </PageLayout>
  );
}
type Submission = { id: string; title: string; status: string; items: number; published: number };
function summary(receipt: Submission) {
  const words = terms.readerIntake;
  switch (receipt.status) {
    case 'queued':
      return words.queued;
    case 'running':
      return words.running;
    case 'checking':
      return words.checking.replace('{count}', String(receipt.items));
    case 'processed':
      return words.processed.replace('{count}', String(receipt.items));
    case 'closed':
      return words.closed;
    default:
      return words.interrupted;
  }
}
export function NextWork() {
  const { data, refetch } = useRead<{
    items: { title: string; status: string; href: string }[];
    submissions?: Submission[];
  }>('workflow.next_actions', {});
  const submissions = data?.submissions ?? [];
  const processing = submissions.some((r) => ['queued', 'running'].includes(r.status));
  useEffect(() => {
    const update = () => void refetch();
    window.addEventListener('ontology:source-submitted', update);
    const timer = processing ? window.setInterval(update, 2000) : undefined;
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('ontology:source-submitted', update);
    };
  }, [processing, refetch]);
  return (
    <>
      {!!submissions.length && (
        <section className={layout.card} id="my-materials">
          <div className={layout.actions}>
            <h2>{terms.readerIntake.received}</h2>
            <Button type="link" onClick={() => void refetch()}>
              {terms.actions.identity_refresh}
            </Button>
          </div>
          <ul>
            {submissions.map((r) => (
              <li key={r.id}>
                <strong>{r.title}</strong> · {summary(r)}
                {r.published > 0 &&
                  ' · ' + terms.readerIntake.published.replace('{count}', String(r.published))}
              </li>
            ))}
          </ul>
        </section>
      )}
      {!!data?.items.length && (
        <section className={layout.card}>
          <h2>{c.r6_next_actions}</h2>
          <ul>
            {data.items.slice(0, 5).map((r) => (
              <li key={r.href + r.title}>
                <Link to={r.href}>{r.title}</Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
