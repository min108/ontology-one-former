import { Alert, Button, Input, Modal, Radio, Select } from 'antd';
import { lazy, Suspense, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, invokeCapability } from '../../api/client';
import type { ElementDetail, ElementVersion } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { useSessionStore } from '../../state/session';
import { FoldRow, LegacyBlock, StatusTag, TechnicalDetails, formatDateTime } from '../../ui';
import { useLifetime } from '../build/shared';
import { businessText } from '../build/businessText';
import styles from '../build/Build.module.css';
import { AssetWorkflow } from './AssetWorkflow';
import { elementHref } from './elementHref';
import { fieldName, objectValue } from './DraftField';

const copy = terms.labels;
const Placement = lazy(async () => ({
  default: (await import('@legacy/components/AssetPlacement')).AssetPlacement,
}));
const Instances = lazy(async () => ({
  default: (await import('@legacy/components/DataInstances')).DataInstances,
}));
const Lineage = lazy(async () => ({
  default: (await import('@legacy/components/SourceLineage')).SourceLineage,
}));
const workflows = {
  start_revision: copy.r4bl_revision,
  archive: copy.r4bl_archive,
  discard_draft: copy.r4bl_discarded,
  restore_version: copy.r4bl_restore,
  submit_draft: terms.actions.submit,
};
type Workflow = keyof typeof workflows;
const commonKinds = ['data', 'rule', 'knowledge', 'skill'];
const editableKinds = [
  ...commonKinds,
  'term',
  'object_type',
  'link_type',
  'metric',
  'position',
  'party',
  'process',
];
const statuses: Record<string, string[]> = {
  confirmed: ['confirmed', 'approved', 'verified', 'demo', 'source_verified', 'published'],
  candidate: ['suggested', 'candidate', 'pending', 'proposed'],
  excluded: ['rejected', 'excluded', 'dismissed'],
};
type Props = { detail: ElementDetail; disabled: boolean; saved: (message: string) => void };

export function Snapshot({ row }: { row: ElementVersion }) {
  const snap = row.snapshot;
  if (!snap) return <p>{copy.r4bl_no_snapshot}</p>;
  const payload = objectValue(snap.payload);
  return (
    <article className={styles.stack}>
      <h3>{typeof snap.title === 'string' ? snap.title : ''}</h3>
      {typeof snap.status === 'string' && <StatusTag status={snap.status} />}
      {[snap.domain, snap.summary].map((v, i) => typeof v === 'string' && v && <p key={i}>{v}</p>)}
      <dl>
        {Object.entries(payload).flatMap(([key, value]) => {
          if (
            !Object.hasOwn(terms.labels, 'r4bl_field_' + key) &&
            !Object.hasOwn(terms.labels, 'r2_card_field_' + key)
          )
            return [];
          const text = businessText(value);
          return text
            ? [
                <div key={key}>
                  <dt>{fieldName(key)}</dt>
                  <dd className={styles.paragraph}>{text}</dd>
                </div>,
              ]
            : [];
        })}
      </dl>
      {Array.isArray(payload.article_sections) &&
        payload.article_sections.map((s, i) => (
          <section key={i}>
            <h4>{String(objectValue(s).title ?? '')}</h4>
            <p className={styles.paragraph}>{String(objectValue(s).content ?? '')}</p>
          </section>
        ))}
      <TechnicalDetails>
        <pre className={styles.paragraph}>{JSON.stringify(snap, null, 2)}</pre>
      </TechnicalDetails>
    </article>
  );
}

export function ElementGovernance({ detail, disabled, saved }: Props) {
  const { entity: e } = detail,
    session = useSessionStore((s) => s.session),
    life = useLifetime();
  const [op, setOp] = useState<Workflow>(),
    [version, setVersion] = useState<ElementVersion>(),
    [reason, setReason] = useState('');
  const [sharing, setSharing] = useState(detail.sharing ?? 'institution'),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const [filter, setFilter] = useState('all'),
    [placement, setPlacement] = useState(false);
  const reader = Boolean(
    session && (session.workspace.readonly || ['viewer', 'analyst'].includes(session.user.role)),
  );
  const edit = Boolean(detail.can_edit && editableKinds.includes(e.kind));
  const canReview = Boolean(session?.permissions.can_review && !reader);
  const currentDraft = ['draft', 'returned'].includes(e.status);
  async function submit() {
    const signal = life.current?.signal;
    if (!op || !reason.trim() || busy || disabled || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      await invokeCapability(
        'element.' + op,
        {
          entity_id: e.id,
          version: e.version,
          reason: reason.trim(),
          ...(op === 'restore_version' && { restore_version: version?.version }),
        },
        { signal },
      );
      if (!signal?.aborted) {
        setOp(undefined);
        setVersion(undefined);
        saved(copy.r4bl_editor_done);
      }
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  function start(action: Workflow) {
    setError('');
    setReason('');
    setOp(action);
  }
  async function share() {
    const signal = life.current?.signal;
    if (!session || busy || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      await api(
        '/federation/entities/' +
          encodeURIComponent(session.workspace.tenant_id) +
          '/' +
          encodeURIComponent(e.id) +
          '/visibility',
        { method: 'POST', signal, body: JSON.stringify({ visibility: sharing }) },
      );
      if (!signal?.aborted) saved(copy.r4bl_editor_done);
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  const links = Object.entries(e.relations ?? {})
    .flatMap(([direction, rows]) =>
      rows.map((row) => {
        const side = direction === 'incoming' ? 'source' : 'target';
        return {
          id: String(row.id),
          target: String(row[side]),
          title: String(row[side + '_title'] ?? ''),
          kind: String(row[side + '_kind'] ?? ''),
          label: String(row.label ?? ''),
          status: String(row.status),
        };
      }),
    )
    .filter((r) => r.title && (filter === 'all' || statuses[filter]?.includes(r.status)));
  return (
    <div className={styles.stack}>
      {error && !op && <Alert type="error" role="alert" title={error} />}
      <div className={styles.actions}>
        {edit && ['published', 'approved'].includes(e.status) && (
          <Button disabled={disabled} onClick={() => start('start_revision')}>
            {workflows.start_revision}
          </Button>
        )}
        {edit && currentDraft && (
          <Button disabled={disabled} onClick={() => start('discard_draft')}>
            {workflows.discard_draft}
          </Button>
        )}
        {edit && currentDraft && !detail.gates?.checks.some((c) => c.status !== 'not_applicable') && (
          <Button disabled={disabled} onClick={() => start('submit_draft')}>
            {workflows.submit_draft}
          </Button>
        )}
        {canReview && editableKinds.includes(e.kind) && ['published', 'approved'].includes(e.status) && (
          <Button disabled={disabled} onClick={() => start('archive')}>
            {workflows.archive}
          </Button>
        )}
      </div>
      {canReview && (e.status === 'approved' || e.status === 'review') && !e.payload.managed_skill && (
        <AssetWorkflow record={e} reviewOnly onSaved={() => saved(copy.r4bl_editor_done)} />
      )}
      {detail.can_set_visibility && (
        <div className={styles.actions}>
          <Select
            aria-label={copy.r4bl_sharing}
            value={sharing}
            onChange={setSharing}
            options={[
              { value: 'institution', label: copy.r4bl_own_institution },
              { value: 'headquarters', label: copy.r4bl_headquarters },
            ]}
          />
          <Button
            loading={busy}
            disabled={disabled || sharing === detail.sharing}
            onClick={() => void share()}
          >
            {copy.r4bl_sharing}
          </Button>
        </div>
      )}
      <FoldRow title={copy.r4bl_related} summary={copy.r4bl_evidence_counts}>
        <Radio.Group
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          options={[
            { value: 'all', label: copy.r4bl_all },
            { value: 'confirmed', label: copy.r4bl_confirmed },
            { value: 'candidate', label: copy.r4bl_candidate_edge },
            { value: 'excluded', label: copy.r4bl_excluded },
          ]}
        />
        <ul>
          {links.map((row) => (
            <li key={row.id}>
              {row.label} · <Link to={elementHref(row.target, row.kind, reader)}>{row.title}</Link>
            </li>
          ))}
        </ul>
        {!!e.restricted_count && (
          <p>
            {e.restricted_count} {copy.r4bl_restricted_items}
          </p>
        )}
        {edit && commonKinds.includes(e.kind) && !e.payload.managed_skill && (
          <Button onClick={() => setPlacement(true)}>{copy.r4bl_manage_relations}</Button>
        )}
        {placement && (
          <Suspense>
            <LegacyBlock page={false}>
              <Placement
                entity={{
                  id: e.id,
                  kind: e.kind,
                  title: e.title,
                  domain: e.domain ?? '',
                  summary: e.summary ?? '',
                  status: e.status,
                  payload: e.payload,
                  version: e.version,
                }}
                onClose={() => setPlacement(false)}
                onSaved={() => {
                  setPlacement(false);
                  saved(copy.r4bl_editor_done);
                }}
              />
            </LegacyBlock>
          </Suspense>
        )}
      </FoldRow>
      {e.kind === 'data' && !reader && (
        <FoldRow title={copy.r4bl_data_instances} summary={copy.r4bl_view_source_record}>
          <Suspense>
            <LegacyBlock page={false}>
              <Lineage assetId={e.id} />
              <Instances standardId={e.id} />
            </LegacyBlock>
          </Suspense>
        </FoldRow>
      )}
      {detail.versions.length > 0 && (
        <FoldRow title={copy.r2_card_versions} summary={String(detail.versions.length)}>
          <div role="region" aria-label={copy.r2_card_versions}>
            <ul>
              {detail.versions.map((row) => (
                <li key={row.id}>
                  <Button type="link" onClick={() => setVersion(row)}>
                    v{row.version} · {formatDateTime(row.created_at)}
                  </Button>{' '}
                  · {row.reason || row.change_note}
                </li>
              ))}
            </ul>
          </div>
        </FoldRow>
      )}
      <Modal
        open={Boolean(version) && !op}
        title={copy.r4bl_snapshot + ' · ' + (version?.version ?? '')}
        onCancel={() => setVersion(undefined)}
        footer={
          session?.user.role === 'admin' && !reader && version?.snapshot ? (
            <Button onClick={() => start('restore_version')}>{workflows.restore_version}</Button>
          ) : null
        }
      >
        {version && <Snapshot row={version} />}
      </Modal>
      <Modal
        open={Boolean(op)}
        title={op ? workflows[op] : undefined}
        onOk={() => void submit()}
        okText={copy.r4bl_confirm}
        cancelText={copy.r4bl_cancel}
        okButtonProps={{ disabled: !reason.trim() || disabled }}
        confirmLoading={busy}
        onCancel={() => !busy && setOp(undefined)}
      >
        {error && <Alert type="error" role="alert" title={error} />}
        <label className={styles.field}>
          {copy.r4bl_reason}
          <Input.TextArea value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
        </label>
      </Modal>
    </div>
  );
}
