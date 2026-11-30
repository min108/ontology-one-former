import { Alert, Button, Modal, Space } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../../api/client';
import { terms } from '../../../i18n/zh-CN';
import { ResourceState, useManagementSession, useResource } from '../shared';

const c = terms.labels;
const files = [
  ['payment-rules.md', c.r12_sample_policy_file],
  ['interview.md', c.r12_sample_interview_file],
  ['contracts.csv', c.r12_sample_contracts_file],
  ['payments.csv', c.r12_sample_payments_file],
  ['authority-review.md', c.r12_sample_authority_file],
  ['special-project.md', c.r12_sample_project_file],
];
type Sample = {
  loaded: boolean;
  archived?: boolean;
  can_clear?: boolean;
  can_restore?: boolean;
  clear_notice?: string;
  source_id?: string;
  data_standards_published?: boolean;
  mappings?: { id: string }[];
  items: { id: string; title: string; kind: string; status: string; version: number }[];
};
type Action = 'load' | 'clear' | 'prepare-mappings';

export default function SampleWorkspace() {
  const { session, canManage } = useManagementSession();
  if (!session) return null;
  return (
    <Samples
      key={session.user.id + '/' + session.workspace.tenant_id}
      tenant={session.workspace.name}
      tenantId={session.workspace.tenant_id}
      canManage={canManage && session.user.home_tenant_id === session.workspace.tenant_id}
    />
  );
}

function Samples({ tenant, tenantId, canManage }: { tenant: string; tenantId: string; canManage: boolean }) {
  const query = useResource<Sample>('/demo/status');
  const [confirm, setConfirm] = useState<'load' | 'clear'>();
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState(''),
    [error, setError] = useState('');
  const active = useRef<AbortController | undefined>(undefined);
  useEffect(() => () => active.current?.abort(), []);
  async function act(action: Action) {
    if (!canManage || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const result = await api<{ restored?: boolean }>('/demo/' + action, {
        method: 'POST',
        body: JSON.stringify({ confirm: true }),
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setMessage(
        action === 'clear'
          ? c.r12_sample_archived
          : action === 'prepare-mappings'
            ? c.r12_sample_prepared
            : result.restored
              ? c.r12_sample_restored
              : c.r12_sample_loaded,
      );
      setConfirm(undefined);
      query.reload();
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!controller.signal.aborted) {
        active.current = undefined;
        setBusy(false);
      }
    }
  }
  const state = query.data;
  return (
    <section id="demo">
      <h2>{c.r12_sample_title}</h2>
      <p>{c.r12_sample_kind_note}</p>
      {query.error || !state ? (
        <ResourceState error={query.error} reload={query.reload} />
      ) : (
        <>
          {state.clear_notice && <p>{state.clear_notice}</p>}
          <Space wrap>
            {!state.loaded && canManage && (
              <Button
                disabled={busy || Boolean(state.archived && !state.can_restore)}
                onClick={() => setConfirm('load')}
              >
                {state.archived ? c.r12_sample_restore : c.r12_sample_load}
              </Button>
            )}
            {state.loaded && (
              <Link to={'/assets?' + new URLSearchParams({ q: c.r12_sample_search })}>
                {c.r12_sample_assets}
              </Link>
            )}
            {state.loaded && canManage && (
              <Button disabled={busy || !state.can_clear} onClick={() => setConfirm('clear')}>
                {c.r12_sample_clear}
              </Button>
            )}
            <Button disabled={busy} onClick={query.reload}>
              {terms.actions.identity_refresh}
            </Button>
          </Space>
          {message && <p role="status">{message}</p>}
          {error && !confirm && <Alert type="error" title={error} />}
          <details>
            <summary>{c.r12_sample_details}</summary>
            <p>
              {c.r12_sample_guide}
              {c.r12_sample_guide_next}
            </p>
            <Space wrap>
              <Link to="/build/sources">{c.r6_source_center}</Link>
              <Link to="/build/ledgers">{c.r6_ledger_hub}</Link>
              {canManage && <Link to="/admin/users">{c.shell_users}</Link>}
              <Link to="/build/skills">{c.r8_skills}</Link>
              <Link to="/apply/assistant">{c.r7_analyst}</Link>
            </Space>
            {state.loaded && canManage && (
              <p>
                <Button
                  disabled={busy || !state.data_standards_published}
                  onClick={() => void act('prepare-mappings')}
                >
                  {state.mappings?.length ? c.r12_sample_fill : c.r12_sample_prepare}
                </Button>
                {!state.data_standards_published && <span>{c.r12_sample_requirement}</span>}
              </p>
            )}
            {state.loaded && state.source_id && (
              <Link to={'/data-sources/' + encodeURIComponent(state.source_id)}>{c.r12_sample_source}</Link>
            )}
          </details>
          {state.loaded && (
            <details>
              <summary>
                {c.r12_sample_inventory} · {state.items.length}
              </summary>
              <ul>
                {state.items.map((item) => (
                  <li key={item.id}>
                    {item.title} · {terms.kinds[item.kind as keyof typeof terms.kinds] ?? item.kind} · V
                    {item.version}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      <details>
        <summary>{c.r12_sample_questions}</summary>
        {[c.r12_sample_q1, c.r12_sample_q2, c.r12_sample_q3].map((q) => (
          <p key={q}>
            {q}{' '}
            <Button
              aria-label={c.r12_sample_copy}
              onClick={() => {
                if (navigator.clipboard)
                  void navigator.clipboard
                    .writeText(q)
                    .then(() => setMessage(c.r12_sample_copied))
                    .catch(() => setMessage(c.r12_sample_copy_manual));
                else setMessage(c.r12_sample_copy_manual);
              }}
            >
              {c.r12_sample_copy}
            </Button>
          </p>
        ))}
        <p>
          {c.r12_sample_expected}
          {c.r12_sample_totals}
          {c.r12_sample_missing}
        </p>
      </details>
      <details>
        <summary>{c.r12_sample_files}</summary>
        <ul>
          {files.map(([name, title]) => (
            <li key={name}>
              <a
                href={'/api/demo/files/' + name + '?' + new URLSearchParams({ workspace_id: tenantId })}
                download
              >
                {title}
              </a>
            </li>
          ))}
        </ul>
      </details>
      <Modal
        open={Boolean(confirm)}
        title={confirm === 'clear' ? c.r12_sample_confirm_clear : c.r12_sample_confirm_load}
        onCancel={() => {
          if (!busy) {
            setConfirm(undefined);
            setError('');
          }
        }}
        onOk={() => confirm && void act(confirm)}
        confirmLoading={busy}
        okText={confirm === 'clear' ? c.r12_sample_confirm_archive : c.r12_sample_confirm_prepare}
        cancelText={terms.actions.cancel}
      >
        <p>{tenant}</p>
        <p>{confirm === 'clear' ? c.r12_sample_clear_note : c.r12_sample_load_note}</p>
        {error && <Alert type="error" title={error} />}
      </Modal>
    </section>
  );
}
