import { Alert, Button, Input, Modal, Select } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { invokeCapability } from '../../api/client';
import type { ElementCreate, ElementDetailResult } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';

const copy = terms.labels;
const newKinds = ['term', 'object_type', 'link_type', 'metric', 'process', 'position', 'party'] as const;
const manualKinds = ['data', 'rule', 'knowledge', 'skill', ...newKinds] as const;
export function ManualAssetCreate({
  kind,
  catalog = false,
  createForGap,
}: {
  kind: string;
  catalog?: boolean;
  createForGap?: (title: string, content: string, signal?: AbortSignal) => Promise<void>;
}) {
  const identity = useBuildIdentity(),
    lifetime = useLifetime(),
    navigate = useNavigate();
  const [open, setOpen] = useState(false),
    [title, setTitle] = useState(''),
    [content, setContent] = useState('');
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const [chosen, setChosen] = useState<string>(manualKinds.find((k) => k === kind) ?? 'data');
  const target = catalog ? chosen : kind;
  const canCreate = createForGap
    ? manualKinds.some((candidate) => candidate === kind)
    : identity.canEdit && (catalog || ['data', 'rule', 'knowledge'].includes(kind));
  if (!canCreate) return null;
  async function create() {
    const signal = lifetime.current?.signal;
    if (busy || !title.trim() || !content.trim() || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      if (createForGap) {
        await createForGap(title.trim(), content.trim(), signal);
        if (!signal?.aborted) setOpen(false);
        return;
      }
      const result = await invokeCapability<ElementDetailResult>(
        'element.create_draft',
        {
          kind: target,
          title: title.trim(),
          summary: content.trim(),
          payload: newKinds.some((k) => k === target)
            ? {
                schema: target + '/1',
                ...(['party', 'position'].includes(target) ? {} : { definition: content.trim() }),
                ...(target === 'position' && { duties: content.trim() }),
              }
            : { content: content.trim() },
        } satisfies ElementCreate,
        { signal },
      );
      if (!signal?.aborted)
        navigate((catalog ? '/ontology/elements/' : '/assets/') + encodeURIComponent(result.data.entity.id));
    } catch (failure) {
      if (!signal?.aborted) setError(failure instanceof Error ? failure.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <>
      <Button
        autoInsertSpace={false}
        onClick={() => {
          setChosen(manualKinds.find((k) => k === kind) ?? 'data');
          setOpen(true);
        }}
      >
        {catalog ? copy.r4bl_new_element : copy.r4a1_legacy_create}
      </Button>
      <Modal
        cancelButtonProps={{ autoInsertSpace: false }}
        open={open}
        title={copy.r4a1_legacy_create_title}
        onCancel={() => !busy && setOpen(false)}
        onOk={() => void create()}
        okText={copy.r4a1_legacy_create_save}
        cancelText={terms.actions.r2_cancel}
        confirmLoading={busy}
        okButtonProps={{ disabled: !title.trim() || !content.trim(), autoInsertSpace: false }}
      >
        <p>{copy.r4a1_legacy_create_note}</p>
        {error && <Alert type="error" role="alert" title={error} />}
        {catalog && (
          <label className={styles.field}>
            {copy.r4bl_new_kind}
            <Select
              aria-label={copy.r4bl_new_kind}
              value={chosen}
              onChange={setChosen}
              options={manualKinds.map((k) => ({ value: k, label: terms.kinds[k] }))}
            />
          </label>
        )}
        <label className={styles.field}>
          {copy.r4a1_legacy_name}
          <Input
            aria-label={copy.r4a1_legacy_name}
            value={title}
            maxLength={250}
            disabled={busy}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <label className={styles.field}>
          {copy.r4a1_legacy_content}
          <Input.TextArea
            aria-label={copy.r4a1_legacy_content}
            value={content}
            maxLength={16000}
            rows={5}
            disabled={busy}
            onChange={(event) => setContent(event.target.value)}
          />
        </label>
      </Modal>
    </>
  );
}
