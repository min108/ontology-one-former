import { Alert, Button } from 'antd';
import { useState } from 'react';
import { api } from '../../api/client';
import { useWorkspaceGuard } from '../../app/useWorkspaceGuard';
import { terms } from '../../i18n/zh-CN';
import { StatusTag } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity, useLifetime } from '../build/shared';
import shared from '../build/Build.module.css';
import styles from './AssetRecords.module.css';

type Visibility = 'institution' | 'headquarters';
type Access = {
  entity: { tenant_name: string; status: string; visibility: Visibility };
  can_set_visibility: boolean;
  visibility_options: Visibility[];
};
type Props = { entityId: string; tenantId: string; canEdit?: boolean; onUpdated?: () => void };
const labels = terms.assetAccess;

export default function AssetVisibility(props: Props) {
  const identity = useBuildIdentity();
  if (!props.tenantId || !props.entityId) return null;
  return <AccessEditor key={JSON.stringify([identity.key, props.tenantId, props.entityId])} {...props} />;
}

function AccessEditor({ entityId, tenantId, canEdit, onUpdated }: Props) {
  const path = '/federation/entities/' + encodeURIComponent(tenantId) + '/' + encodeURIComponent(entityId);
  const source = useResource<Access>(path);
  const life = useLifetime();
  const [draft, setDraft] = useState<Visibility | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const access = source.data;
  const current = access?.entity.visibility;
  const chosen = draft ?? current;
  const editable = !!(canEdit && access?.can_set_visibility && access.visibility_options.length > 1);
  const dirty = editable && !!draft && draft !== current;
  useWorkspaceGuard(dirty || busy);

  async function save() {
    const signal = life.current?.signal;
    if (!dirty || !draft || !signal || signal.aborted || busy || !access?.visibility_options.includes(draft))
      return;
    setBusy(true);
    setSaved(false);
    setError('');
    try {
      await api(path + '/visibility', {
        method: 'POST',
        body: JSON.stringify({ visibility: draft }),
        signal,
      });
      if (signal.aborted) return;
      setDraft(null);
      setSaved(true);
      source.reload();
      onUpdated?.();
    } catch (cause) {
      if (!signal.aborted) setError(cause instanceof Error ? cause.message : terms.labels.r2_failure);
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }
  if (!access || source.error) return <ResourceState error={source.error} reload={source.reload} />;
  return (
    <aside aria-label={labels.section} className={shared.card}>
      <div className={shared.toolbar}>
        <strong>{access.entity.tenant_name}</strong>
        <StatusTag status={access.entity.status} />
      </div>
      <div className={shared.toolbar}>
        <span>
          {terms.labels.r4bl_sharing} · {labels[access.entity.visibility]}
        </span>
        {editable && (
          <>
            <select
              className={styles.choice}
              aria-label={labels.edit}
              value={chosen}
              disabled={busy}
              onChange={(event) => {
                setDraft(event.target.value as Visibility);
                setError('');
                setSaved(false);
              }}
            >
              {access.visibility_options.map((option) => (
                <option key={option} value={option}>
                  {labels[option]}
                </option>
              ))}
            </select>
            <Button loading={busy} disabled={!dirty || busy} onClick={() => void save()}>
              {labels.save}
            </Button>
          </>
        )}
      </div>
      <p className={shared.muted}>
        {chosen === 'headquarters' || current === 'headquarters' ? labels.sharedNote : labels.ownNote}
      </p>
      {error && <Alert type="error" showIcon title={error} />}
      {saved && <p role="status">{labels.saved}</p>}
    </aside>
  );
}
