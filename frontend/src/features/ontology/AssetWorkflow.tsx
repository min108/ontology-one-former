import { Alert, Button, Input, Modal } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import { useWorkspaceDialogGuard } from '../../app/useWorkspaceGuard';
import { terms } from '../../i18n/zh-CN';
import { useSessionStore } from '../../state/session';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';
import type { RecordData } from './assetRecord';
const c = terms.labels;
const labels = {
  submit: c.r12_asset_send,
  approve: c.r12_asset_approve,
  return: c.r12_asset_return,
  publish: c.r12_asset_publish,
  revise: c.r12_asset_revise,
  archive: c.r12_asset_archive,
};
type Action = keyof typeof labels;
export function AssetWorkflow({
  record,
  onSaved,
  reviewOnly = false,
}: {
  record: Pick<RecordData, 'id' | 'payload' | 'version' | 'status'>;
  onSaved: () => void;
  reviewOnly?: boolean;
}) {
  const identity = useBuildIdentity(),
    session = useSessionStore((s) => s.session),
    life = useLifetime();
  const [action, setAction] = useState<Action>(),
    [reason, setReason] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false);
  useWorkspaceDialogGuard(action || '', reason);
  const state = record.status,
    edit = identity.canEdit,
    review = Boolean(session?.permissions.can_review && !session.workspace.readonly);
  const allowed: Record<Action, boolean> = {
    submit: edit && ['draft', 'returned'].includes(state) && !reviewOnly,
    approve: review && state === 'review',
    return: review && state === 'review',
    publish: review && state === 'approved',
    revise: edit && state !== 'draft' && !reviewOnly,
    archive: edit && state !== 'archived' && !reviewOnly,
  };
  if (
    record.payload.managed_skill ||
    record.payload.active_asset === false ||
    record.payload.snapshot_readonly
  )
    return null;
  async function perform() {
    const signal = life.current?.signal;
    if (!action || !allowed[action] || !reason.trim() || signal?.aborted || busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/entities/' + encodeURIComponent(record.id) + '/action', {
        method: 'POST',
        signal,
        body: JSON.stringify({ action, reason: reason.trim(), expected_version: record.version }),
      });
      if (!signal?.aborted) {
        setAction(undefined);
        onSaved();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <div className={styles.actions}>
      {(Object.keys(labels) as Action[])
        .filter((k) => allowed[k])
        .map((k) => (
          <Button
            key={k}
            aria-label={k === 'archive' ? c.r12_asset_archive_short : labels[k]}
            onClick={() => {
              setReason('');
              setError('');
              setAction(k);
            }}
          >
            {k === 'archive' ? c.r12_asset_archive_short : labels[k]}
          </Button>
        ))}
      <Modal
        open={Boolean(action)}
        title={action && labels[action]}
        onCancel={() => !busy && setAction(undefined)}
        onOk={() => void perform()}
        confirmLoading={busy}
        okText={action && c.r12_asset_confirm + labels[action]}
        cancelText={c.r4bl_cancel}
        cancelButtonProps={{ 'aria-label': c.r4bl_cancel }}
        okButtonProps={{ disabled: !reason.trim() }}
      >
        <label className={styles.field}>
          {c.r12_asset_opinion}
          <Input.TextArea
            aria-label={c.r12_asset_opinion}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
          />
        </label>
        {action && ['submit', 'approve', 'publish'].includes(action) && <p>{c.r4a1_legacy_sod}</p>}
        {error && (
          <div>
            <Alert role="alert" type="error" title={error} />
            <Link to={'/ontology/elements/' + encodeURIComponent(record.id) + '?repair=1'}>
              {c.r4a1_legacy_repair}
            </Link>
          </div>
        )}
      </Modal>
    </div>
  );
}
