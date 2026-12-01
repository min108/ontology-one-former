import { Input, Modal, Select } from 'antd';
import { useState } from 'react';
import { useWorkspaceDialogGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { BusinessDatePicker } from '../../../ui';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
import { c, outputLines, revision, type WorkDossier, type Suggestion, type WorkRecord } from './model';

export function TaskForm({
  data,
  initial,
  close,
  done,
}: {
  data: WorkDossier;
  initial?: Suggestion;
  close: () => void;
  done: (id: string) => void;
}) {
  const row = data.entity,
    editing = row.kind === 'task';
  const currentOwner =
    editing && data.task_assignees?.some((m) => m.id === row.payload.owner_user_id)
      ? row.payload.owner_user_id || ''
      : '';
  const [form, setForm] = useState({
    title: editing ? row.title : (initial?.title ?? ''),
    task_type: editing ? (row.payload.task_type ?? '') : (initial?.task_type ?? 'material'),
    owner: data.scenario_id ? currentOwner : (row.payload.owner ?? ''),
    due_date: row.payload.due_date ?? '',
    instruction: editing ? (row.payload.instruction ?? row.summary) : (initial?.instruction ?? ''),
  });
  const [base] = useState(() => revision(row));
  const set = (key: keyof typeof form, value: string) => setForm((old) => ({ ...old, [key]: value })),
    action = useWorkAction();
  const type = data.types.find((t) => t.value === form.task_type);
  useWorkspaceDialogGuard('work-task-form', form);
  async function save() {
    const { task_type, owner, ...fields } = form;
    await action.run<{ id: string }>(
      editing ? 'work.task_update' : 'work.task_create',
      {
        ...base,
        ...fields,
        ...(!editing || !data.scenario_id || (owner && owner !== currentOwner) ? { owner } : {}),
        ...(task_type ? { task_type } : {}),
        ...(editing ? { summary: form.instruction } : {}),
      },
      (result) => {
        close();
        done(result.id);
      },
    );
  }
  return (
    <Modal
      open
      title={editing ? c.taskArrangements : initial ? c.adopt : c.splitTitle}
      onCancel={close}
      okText={editing ? c.saveTask : c.newTask}
      cancelText={terms.actions.cancel}
      onOk={() => void save()}
      confirmLoading={action.busy}
      okButtonProps={{
        disabled:
          !form.title.trim() ||
          !form.instruction.trim() ||
          (!editing && (!form.task_type || Boolean(data.scenario_id && !form.owner))),
      }}
    >
      <div className={styles.stack}>
        {action.feedback}
        <label>
          {c.type}
          <Select
            aria-label={c.type}
            value={form.task_type || undefined}
            options={data.types.map((t) => ({ value: t.value, label: t.label }))}
            onChange={(v) => set('task_type', v)}
          />
        </label>
        {type && <p>{type.description}</p>}
        <label>
          {c.taskName}
          <Input
            maxLength={150}
            aria-label={c.taskName}
            value={form.title}
            onChange={(e) => set('title', e.target.value)}
          />
        </label>
        <label>
          {c.assignee}
          {data.scenario_id ? (
            <Select
              aria-label={c.assignee}
              showSearch
              optionFilterProp="label"
              value={form.owner || undefined}
              placeholder={editing ? row.payload.owner : undefined}
              options={data.task_assignees?.map((m) => ({ value: m.id, label: m.label }))}
              onChange={(v) => set('owner', v)}
            />
          ) : (
            <Input
              value={form.owner}
              aria-label={c.assignee}
              onChange={(e) => set('owner', e.target.value)}
            />
          )}
        </label>
        <label>
          {c.deadline}
          <BusinessDatePicker
            value={form.due_date}
            aria-label={c.deadline}
            onChange={(v) => set('due_date', v)}
          />
        </label>
        <label>
          {c.taskInstruction}
          <Input.TextArea
            rows={3}
            aria-label={c.taskInstruction}
            value={form.instruction}
            onChange={(e) => set('instruction', e.target.value)}
          />
        </label>
        {initial?.rationale && <p>{initial.rationale}</p>}
        {type && (
          <div>
            <strong>{c.taskChecks}</strong>
            <ul>
              {type.checks.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Modal>
  );
}
export function ProjectForm({ row, close, done }: { row: WorkRecord; close: () => void; done: () => void }) {
  const p = row.payload,
    [form, setForm] = useState({
      title: row.title,
      domain: row.domain,
      owner: p.owner ?? '',
      due: p.due_date ?? '',
      objective: p.objective ?? row.summary,
      scope: p.scope ?? '',
      outputs: outputLines(p.expected_outputs).join('\n'),
    });
  const [base] = useState(() => revision(row));
  const set = (key: keyof typeof form, value: string) => setForm((old) => ({ ...old, [key]: value })),
    action = useWorkAction();
  useWorkspaceDialogGuard('work-project-form', form);
  return (
    <Modal
      open
      title={c.editProject}
      onCancel={close}
      okText={c.saveProject}
      cancelText={terms.actions.cancel}
      confirmLoading={action.busy}
      okButtonProps={{ disabled: !form.title.trim() }}
      onOk={() =>
        void action.run(
          'work.project_update',
          {
            ...base,
            title: form.title,
            domain: form.domain,
            owner: form.owner,
            due_date: form.due,
            objective: form.objective,
            summary: form.objective,
            scope: form.scope,
            expected_outputs: outputLines(form.outputs),
          },
          () => {
            close();
            done();
          },
        )
      }
    >
      <div className={styles.stack}>
        {action.feedback}
        {(
          [
            ['title', c.name],
            ['domain', c.domain],
            ['owner', c.organizer],
          ] as const
        ).map(([k, label]) => (
          <label key={k}>
            {label}
            <Input aria-label={label} value={form[k]} onChange={(e) => set(k, e.target.value)} />
          </label>
        ))}
        <label>
          {c.due}
          <BusinessDatePicker aria-label={c.due} value={form.due} onChange={(v) => set('due', v)} />
        </label>
        {(
          [
            ['objective', c.objective],
            ['scope', c.scope],
            ['outputs', c.outputs],
          ] as const
        ).map(([k, label]) => (
          <label key={k}>
            {label}
            <Input.TextArea
              rows={2}
              aria-label={label}
              value={form[k]}
              onChange={(e) => set(k, e.target.value)}
            />
          </label>
        ))}
      </div>
    </Modal>
  );
}
type Decision = keyof typeof c.actionLabels | 'archive' | 'reopenProject';
export function DecisionForm({
  row,
  action: choice,
  note,
  close,
  done,
}: {
  row: WorkRecord;
  action: Decision;
  note?: string;
  close: () => void;
  done: () => void;
}) {
  const [reason, setReason] = useState(''),
    action = useWorkAction(),
    approve = choice === 'approve' || choice === 'return',
    project = row.kind === 'project';
  const [base] = useState(() => revision(row));
  const label =
    choice === 'archive'
      ? c.archiveAction
      : choice === 'reopenProject'
        ? c.reopenProject
        : c.actionLabels[choice];
  useWorkspaceDialogGuard('work-decision', { reason, choice });
  return (
    <Modal
      open
      title={label}
      onCancel={close}
      okText={label}
      cancelText={terms.actions.cancel}
      confirmLoading={action.busy}
      okButtonProps={{ disabled: !['claim', 'submit'].includes(choice) && !reason.trim() }}
      onOk={() =>
        void action.run(
          project ? 'work.project_act' : approve ? 'work.task_decide' : 'work.task_act',
          {
            ...base,
            action: choice === 'reopenProject' ? 'revise' : choice,
            reason,
            ...(choice === 'submit' ? { delivery_note: note } : {}),
          },
          () => {
            close();
            done();
          },
        )
      }
    >
      <div className={styles.stack}>
        {action.feedback}
        <strong>{row.title}</strong>
        {choice === 'submit' && <p>{c.submitInfo}</p>}
        <label>
          {c.reason}
          <Input.TextArea
            rows={3}
            aria-label={c.reason}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
      </div>
    </Modal>
  );
}
export function WorkHistory({ data }: { data: WorkDossier }) {
  return (
    <section className={styles.card}>
      <h2>{data.entity.kind === 'task' ? c.taskHistory : c.projectHistory}</h2>
      {data.activities.length ? (
        <ol>
          {data.activities.map((event) => (
            <li key={event.id}>
              <strong>{event.action}</strong> · {event.actor} ·{' '}
              <time>{event.created_at.slice(0, 16).replace('T', ' ')}</time>
              {event.detail && <p>{event.detail}</p>}
            </li>
          ))}
        </ol>
      ) : (
        <p>{c.noHistory}</p>
      )}
    </section>
  );
}
