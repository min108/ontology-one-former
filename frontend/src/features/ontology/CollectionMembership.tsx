import { Alert, Button, Input, Modal, Select } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { invokeCapability } from '../../api/client';
import type { ShelfList } from '../../api/generated/types';
import { useWorkspaceDialogGuard } from '../../app/useWorkspaceGuard';
import { terms } from '../../i18n/zh-CN';
import { FoldRow } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';
const c = terms.labels;
export function CollectionMembership({ assetId }: { assetId: string }) {
  const identity = useBuildIdentity(),
    life = useLifetime();
  const current = useResource<{ items: { id: string; title: string }[] }>(
    '/knowledge/memberships/' + encodeURIComponent(assetId),
    identity.canRead,
  );
  const [open, setOpen] = useState(false),
    [q, setQ] = useState(''),
    [id, setId] = useState(''),
    [reason, setReason] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  useWorkspaceDialogGuard(open ? 'membership' : '', { id, reason });
  const query = '&q=' + encodeURIComponent(q) + '&page_size=60';
  const topics = useResource<ShelfList>('/v2/knowledge/collections?view=topic' + query, open);
  const projects = useResource<ShelfList>('/v2/knowledge/collections?view=project' + query, open);
  const included = current.data?.items.some((r) => r.id === id);
  const choices = new Map(
    [...(current.data?.items ?? []), ...(topics.data?.items ?? []), ...(projects.data?.items ?? [])].map(
      (r) => [r.id, r.title],
    ),
  );
  async function save() {
    const signal = life.current?.signal;
    if (!identity.canEdit || !id || !reason.trim() || busy || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      await invokeCapability(
        'collection.manage_member',
        { collection_id: id, asset_id: assetId, action: included ? 'remove' : 'add', reason: reason.trim() },
        { signal },
      );
      if (!signal?.aborted) {
        current.reload();
        setOpen(false);
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  if (!identity.canRead) return null;
  return (
    <FoldRow title={c.r12_asset_membership} summary={String(current.data?.items.length ?? 0)}>
      {current.error ? (
        <ResourceState error={current.error} reload={current.reload} />
      ) : (
        <ul>
          {current.data?.items.map((r) => (
            <li key={r.id}>
              <Link to={'/ontology/collections/' + encodeURIComponent(r.id)}>{r.title}</Link>
            </li>
          ))}
        </ul>
      )}
      {identity.canEdit && (
        <Button
          onClick={() => {
            setQ('');
            setId('');
            setReason('');
            setError('');
            setOpen(true);
          }}
        >
          {c.r12_asset_membership}
        </Button>
      )}
      <Modal
        open={open}
        title={c.r12_asset_membership}
        onCancel={() => !busy && setOpen(false)}
        okText={included ? c.r4bl_member_remove : c.r4bl_member_add}
        cancelText={c.r4bl_cancel}
        onOk={() => void save()}
        confirmLoading={busy}
        okButtonProps={{ disabled: !id || !reason.trim() || !!current.error || !current.data }}
      >
        <div className={styles.stack}>
          <Select
            aria-label={c.r12_asset_pick_collection}
            showSearch={{ onSearch: setQ, filterOption: false }}
            value={id || undefined}
            onChange={setId}
            options={Array.from(choices, ([value, label]) => ({ value, label }))}
          />
          <Input.TextArea
            aria-label={c.r4bl_reason}
            placeholder={c.r4bl_reason}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          {(error || topics.error || projects.error) && (
            <Alert role="alert" type="error" title={error || topics.error || projects.error} />
          )}
        </div>
      </Modal>
    </FoldRow>
  );
}
