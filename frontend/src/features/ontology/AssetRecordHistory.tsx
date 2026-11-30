import { Alert, Button, Input, Modal, Pagination, Radio } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import type { ElementVersion } from '../../api/generated/types';
import { useWorkspaceDialogGuard } from '../../app/useWorkspaceGuard';
import { terms } from '../../i18n/zh-CN';
import { useSessionStore } from '../../state/session';
import { formatDateTime } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';
import { Snapshot } from './ElementGovernance';
import { elementHref } from './elementHref';
import { inactiveAsset, type RecordData } from './assetRecord';
const c = terms.labels;
export function AssetHistory({ record, onSaved }: { record: RecordData; onSaved: () => void }) {
  const identity = useSessionStore((s) => s.session),
    life = useLifetime();
  const history = useResource<{ items: ElementVersion[] }>(
    '/entities/' + encodeURIComponent(record.id) + '/versions',
  );
  const [reading, setReading] = useState<ElementVersion>(),
    [restoring, setRestoring] = useState<number>(),
    [reason, setReason] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  useWorkspaceDialogGuard(restoring ? String(restoring) : '', reason);
  const allowed =
    identity?.user.role === 'admin' &&
    identity.permissions.can_edit &&
    !identity.workspace.readonly &&
    !record.payload.managed_skill &&
    !record.payload.snapshot_readonly &&
    !inactiveAsset(record.payload);
  async function restore() {
    const signal = life.current?.signal;
    if (!allowed || !restoring || reason.trim().length < 2 || busy || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      await api('/entities/' + encodeURIComponent(record.id) + '/restore', {
        method: 'POST',
        signal,
        body: JSON.stringify({ version: restoring, expected_version: record.version, reason: reason.trim() }),
      });
      if (!signal?.aborted) {
        setRestoring(undefined);
        history.reload();
        onSaved();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  if (!history.data || history.error) return <ResourceState error={history.error} reload={history.reload} />;
  return (
    <section className={styles.card}>
      <h2>{c.r12_asset_history}</h2>
      <ol>
        {history.data.items.map((r) => (
          <li key={r.id}>
            <span>
              {c.r12_asset_version} {r.version}
            </span>{' '}
            · {formatDateTime(r.created_at)}
            <p>{r.reason || r.change_note}</p>
            <Button disabled={!r.snapshot} onClick={() => setReading(r)}>
              {c.r4bl_snapshot}
            </Button>
            {allowed && r.snapshot && (
              <Button
                onClick={() => {
                  setRestoring(r.version);
                  setReason('');
                  setError('');
                }}
              >
                {c.r12_asset_restore}
              </Button>
            )}
          </li>
        ))}
      </ol>
      <Modal open={!!reading} title={c.r4bl_snapshot} onCancel={() => setReading(undefined)} footer={null}>
        {reading && <Snapshot row={reading} />}
      </Modal>
      <Modal
        open={restoring !== undefined}
        title={c.r12_asset_restore_version + ' V' + restoring}
        okText={c.r12_asset_restore_confirm}
        cancelText={c.r4bl_cancel}
        onCancel={() => !busy && setRestoring(undefined)}
        confirmLoading={busy}
        okButtonProps={{ disabled: reason.trim().length < 2 }}
        onOk={() => void restore()}
      >
        <label>
          {c.r12_asset_restore_reason}
          <Input.TextArea
            aria-label={c.r12_asset_restore_reason}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        {error && <Alert role="alert" type="error" title={error} />}
      </Modal>
    </section>
  );
}
type Relation = {
  id: string;
  source: string;
  target: string;
  source_title?: string;
  source_kind?: string;
  target_title?: string;
  target_kind?: string;
  label?: string;
  status?: string;
  payload?: string | Record<string, unknown>;
};
function relationReason(value: Relation['payload']): string {
  try {
    const data = typeof value === 'string' ? JSON.parse(value) : value;
    const reason = data?.review_reason || data?.reason;
    return typeof reason === 'string' ? reason : '';
  } catch {
    return '';
  }
}
export function AssetRelations({ id }: { id: string }) {
  const [params, setParams] = useSearchParams();
  const filters = {
    all: c.r4bl_all,
    confirmed: c.r4bl_confirmed,
    candidate: c.r4bl_candidate_edge,
    rejected: c.r4bl_excluded,
  };
  const key = params.get('relation_filter') as keyof typeof filters;
  const filter = Object.hasOwn(filters, key) ? key : 'all';
  const page = Math.max(1, Math.floor(Number(params.get('relation_page')) || 1));
  const result = useResource<{ items: Relation[]; total: number }>(
    '/relations?' +
      new URLSearchParams({
        node: id,
        status: filter === 'all' ? '' : filter,
        page: String(page),
        page_size: '60',
      }),
  );
  function change(f: string, n: number) {
    const next = new URLSearchParams(params);
    next.set('relation_filter', f);
    next.set('relation_page', String(n));
    setParams(next);
  }
  return (
    <section className={styles.card}>
      <h2>{c.r12_asset_relations}</h2>
      <Radio.Group
        aria-label={c.r12_asset_relations}
        value={filter}
        options={Object.entries(filters).map(([value, label]) => ({ value, label }))}
        onChange={(e) => change(e.target.value, 1)}
      />
      {!result.data || result.error ? (
        <ResourceState error={result.error} reload={result.reload} />
      ) : (
        <>
          <p>{result.data.total ? c.r12_rel_total + ' · ' + result.data.total : c.r12_rel_empty}</p>
          <ul>
            {result.data.items.map((r) => {
              const inbound = r.target === id,
                peer = inbound ? r.source : r.target,
                kind = inbound ? r.source_kind : r.target_kind;
              return (
                <li key={r.id}>
                  {inbound ? c.r12_rel_in : c.r12_rel_out} · {r.label} ·{' '}
                  {filters[r.status as keyof typeof filters] ||
                    terms.statuses.relation[r.status as keyof typeof terms.statuses.relation]}{' '}
                  <Link to={elementHref(peer, kind ?? '')}>
                    {(inbound ? r.source_title : r.target_title) || peer}
                  </Link>{' '}
                  ·{' '}
                  <Link to={'/graph?node=' + encodeURIComponent(peer) + '&mode=focus'}>
                    {c.r12_asset_graph_object}
                  </Link>
                  {relationReason(r.payload) && <p>{relationReason(r.payload)}</p>}
                </li>
              );
            })}
          </ul>
          <Pagination
            current={page}
            pageSize={60}
            total={result.data.total}
            hideOnSinglePage
            showSizeChanger={false}
            onChange={(n) => change(filter, n)}
          />
        </>
      )}
    </section>
  );
}
