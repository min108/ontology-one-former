import { Alert, Button, Checkbox, Input, Select } from 'antd';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { ConfirmCard, PageHeader, PageLayout, StatusTag } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import { invoke, useRead } from '../../ontology/objects/model';
import { useBuildIdentity, useLifetime } from '../shared';
import layout from '../Build.module.css';
import { c } from './model';

type Task = {
  id: string;
  title: string;
  version: number;
  status: string;
  scene_title: string;
  owner: string;
  owner_user_id?: string;
  task_assignees: { id: string; label: string }[];
  instruction: string;
  delivery_note: string;
  checklist: { item: string; done: boolean }[];
  missing: string[];
  can_edit: boolean;
  can_review: boolean;
  objects: { target: string; title: string; role: string }[];
};
const roles: Record<string, string> = {
  work_object: c.r6_task_object,
  source_material: c.r6_task_source,
  dataset: c.r6_ledger_hub,
  produced_asset: c.r6_task_output,
};
const actions: Record<string, string> = {
  claim: c.r6_task_claim,
  submit: c.r6_task_submit,
  complete: c.r6_task_complete,
  return: c.r6_task_return,
  approve: c.r6_task_approve,
  revise: c.r6_task_revise,
};
function Form({ task, scene, reload }: { task: Task; scene: string; reload: () => Promise<unknown> }) {
  const [check, setCheck] = useState(task.checklist.map((x) => x.done)),
    [delivery, setDelivery] = useState(task.delivery_note),
    [reason, setReason] = useState('');
  const [role, setRole] = useState('work_object'),
    [q, setQ] = useState(''),
    [target, setTarget] = useState<string>(),
    [pending, setPending] = useState('');
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    life = useLifetime();
  const [newOwner, setNewOwner] = useState<string>();
  const dirty =
    Boolean(newOwner && newOwner !== task.owner_user_id) ||
    delivery !== task.delivery_note ||
    check.some((v, i) => v !== task.checklist[i].done);
  useWorkspaceGuard(dirty || busy);
  const options = useRead<{ items: { id: string; title: string }[] }>(
    'element.list',
    { q, page: 1, page_size: 30 },
    !!q,
  );
  const editable = task.can_edit && ['draft', 'active', 'pending', 'returned'].includes(task.status);
  const review = task.can_review && task.status === 'review';
  async function save(action: string, fields: Record<string, unknown>) {
    if (busy) return;
    const signal = life.current?.signal;
    setBusy(true);
    setError('');
    try {
      await invoke(
        'scenario.task_' + action,
        { scenario_id: scene, task_id: task.id, version: task.version, ...fields },
        signal,
      );
      if (!signal?.aborted) {
        setPending('');
        await reload();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  const allowed = [
    ...(editable ? (task.status !== 'active' ? ['claim', 'submit'] : ['submit']) : []),
    ...(review ? ['approve', 'return'] : []),
    ...(task.can_edit && task.status === 'approved' ? ['complete'] : []),
    ...(task.can_edit && task.status === 'completed' ? ['revise'] : []),
  ];
  return (
    <>
      <section className={layout.card}>
        <h2>{c.r6_task_center}</h2>
        <StatusTag status={task.status} />
        <p>
          {c.r6_owner} · {task.owner}
        </p>
        {editable && (
          <label>
            {c.r6_owner}
            <Select
              aria-label={c.r6_owner}
              showSearch
              optionFilterProp="label"
              placeholder={task.owner}
              value={newOwner || task.task_assignees.find((m) => m.id === task.owner_user_id)?.id}
              options={task.task_assignees.map((m) => ({ value: m.id, label: m.label }))}
              onChange={setNewOwner}
            />
          </label>
        )}
        <ul>
          {task.checklist.map((x, i) => (
            <li key={x.item}>
              <Checkbox
                checked={check[i]}
                disabled={!editable || busy}
                onChange={(e) => setCheck(check.map((v, j) => (i === j ? e.target.checked : v)))}
              >
                {x.item}
              </Checkbox>
            </li>
          ))}
        </ul>
        <label>
          {c.r6_delivery_note}
          <Input.TextArea
            value={delivery}
            maxLength={4000}
            disabled={!editable || busy}
            onChange={(e) => setDelivery(e.target.value)}
          />
        </label>
        {editable && (
          <Button
            disabled={!dirty || busy}
            onClick={() =>
              void save('save', {
                checklist: check,
                delivery_note: delivery,
                ...(newOwner && newOwner !== task.owner_user_id ? { owner_user_id: newOwner } : {}),
              })
            }
          >
            {c.r6_save_record}
          </Button>
        )}
      </section>
      <section className={layout.card}>
        <h2>{c.r6_task_objects}</h2>
        <ul>
          {task.objects.map((o) => (
            <li key={o.target + o.role}>
              {roles[o.role]} · <Link to={'/ontology/elements/' + o.target}>{o.title}</Link>
            </li>
          ))}
        </ul>
        {editable && (
          <div className={layout.stack}>
            <Select
              aria-label={c.r6_relation_role}
              value={role}
              options={Object.entries(roles).map(([value, label]) => ({ value, label }))}
              onChange={setRole}
            />
            <Input.Search aria-label={c.r6_find_ref} onSearch={setQ} />
            <Select
              aria-label={c.r6_references}
              value={target}
              onChange={setTarget}
              options={options.data?.items.map((x) => ({ value: x.id, label: x.title }))}
            />
            <Button
              disabled={!target || busy || dirty}
              onClick={() => void save('link', { entity_id: target, role })}
            >
              {c.r6_add_ref}
            </Button>
          </div>
        )}
      </section>
      {!!allowed.length && (
        <section className={layout.card}>
          <h2>{c.r6_next_actions}</h2>
          {task.missing.length > 0 && (
            <ul>
              {task.missing.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          )}
          <label>
            {c.r6_handling_reason}
            <Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </label>
          <div className={layout.actions}>
            {allowed.map((a) => (
              <Button
                key={a}
                disabled={
                  busy ||
                  dirty ||
                  (a === 'submit' && !!task.missing.length) ||
                  (['complete', 'revise', 'return', 'approve'].includes(a) && !reason.trim())
                }
                onClick={() => setPending(a)}
              >
                {actions[a]}
              </Button>
            ))}
          </div>
        </section>
      )}
      {pending && (
        <ConfirmCard
          level={['approve', 'return'].includes(pending) ? 'L3' : 'L2'}
          summary={actions[pending]}
          confirmLabel={actions[pending]}
          impact={c.r6_task_action_effect}
          busy={busy}
          onCancel={() => setPending('')}
          onConfirm={() =>
            void save(['approve', 'return'].includes(pending) ? 'decide' : 'act', { action: pending, reason })
          }
        />
      )}
      {error && <Alert role="alert" type="error" title={error} />}
    </>
  );
}
export default function TaskPage() {
  const { id = '', taskId = '' } = useParams(),
    { key } = useBuildIdentity();
  const result = useRead<Task>('scenario.task_get', { scenario_id: id, task_id: taskId });
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={result.data?.title || c.r6_task_center}
          lead={result.data?.instruction}
          back={{ href: '/build/scenarios/' + id, label: result.data?.scene_title || c.r6_scenes }}
        />
      }
    >
      {result.error || !result.data ? (
        <ResourceState error={result.error?.message} reload={() => void result.refetch()} />
      ) : (
        <Form
          key={key + id + taskId + result.data.version}
          task={result.data}
          scene={id}
          reload={result.refetch}
        />
      )}
    </PageLayout>
  );
}
