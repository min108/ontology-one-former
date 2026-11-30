import { Button, Checkbox, Input, Modal, Select } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useWorkspaceDialogGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { ResourceState, useResource } from '../../admin/shared';
import { selectableEntities } from '../../ontology/selectableEntities';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
import {
  c,
  kindLabel,
  revision,
  statusLabel,
  workHref,
  type WorkObject,
  type WorkRecord,
  type WorkRole,
} from './model';

const roleKeys = Object.keys(c.objectRoles) as WorkRole[];
const roleKinds: Record<WorkRole, string[]> = {
  source_material: ['material'],
  dataset: ['dataset'],
  produced_asset: ['rule', 'data', 'skill', 'knowledge', 'dataset'],
  work_object: ['rule', 'data', 'skill', 'knowledge', 'material', 'dataset', 'case', 'issue'],
};

function AddObject({ row, close, reload }: { row: WorkRecord; close: () => void; reload: () => void }) {
  const [role, setRole] = useState<WorkRole>('work_object'),
    [kind, setKind] = useState('rule');
  const [search, setSearch] = useState(''),
    [page, setPage] = useState(1),
    [selected, setSelected] = useState(''),
    [required, setRequired] = useState(false);
  const result = useResource<{
    items: { id: string; title: string; kind: string; status: string; payload: unknown }[];
    total: number;
  }>('/entities?' + new URLSearchParams({ kind, q: search, page_size: '15', page: String(page) }));
  const action = useWorkAction(),
    options = selectableEntities(result.data?.items);
  const [base] = useState(() => revision(row));
  useWorkspaceDialogGuard('add-work-object', { role, kind, selected, required });
  function chooseRole(value: WorkRole) {
    setRole(value);
    setKind((current) => (roleKinds[value].includes(current) ? current : roleKinds[value][0]));
    setSelected('');
    setPage(1);
  }
  return (
    <Modal
      open
      title={c.objectDialog}
      onCancel={close}
      okText={c.linkObject}
      cancelText={terms.actions.cancel}
      okButtonProps={{ disabled: !selected || !options.some((x) => x.id === selected) }}
      confirmLoading={action.busy}
      onOk={() =>
        void action.run('work.object_link', { ...base, target_id: selected, role, required }, () => {
          close();
          reload();
        })
      }
    >
      <div className={styles.stack}>
        {action.feedback}
        <div role="group" aria-label={c.role} className={styles.toolbar}>
          {roleKeys.map((key) => (
            <Button key={key} aria-pressed={key === role} onClick={() => chooseRole(key)}>
              {c.objectRoles[key]}
            </Button>
          ))}
        </div>
        <label>
          {c.kind}
          <Select
            aria-label={c.kind}
            value={kind}
            options={roleKinds[role].map((k) => ({ value: k, label: kindLabel(k) }))}
            onChange={(k) => {
              setKind(k);
              setSelected('');
              setPage(1);
            }}
          />
        </label>
        <Input
          aria-label={c.objectSearch}
          placeholder={c.objectSearch}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
            setSelected('');
          }}
        />
        {!result.data || result.error ? (
          <ResourceState error={result.error} reload={result.reload} />
        ) : (
          <>
            <div role="group" aria-label={c.chooseObject} className={styles.stack}>
              {options.map((item) => (
                <Button
                  key={item.id}
                  type={item.id === selected ? 'primary' : 'default'}
                  aria-pressed={item.id === selected}
                  onClick={() => setSelected(item.id)}
                >
                  {item.title} · {item.id}
                </Button>
              ))}
            </div>
            {!options.length && <p>{c.noObjects}</p>}
            {result.data.total > 15 && (
              <div className={styles.toolbar}>
                <Button
                  disabled={page === 1}
                  onClick={() => {
                    setPage(page - 1);
                    setSelected('');
                  }}
                >
                  {c.previousPage}
                </Button>
                <span>
                  {page} / {Math.ceil(result.data.total / 15)}
                </span>
                <Button
                  disabled={page * 15 >= result.data.total}
                  onClick={() => {
                    setPage(page + 1);
                    setSelected('');
                  }}
                >
                  {c.nextPage}
                </Button>
              </div>
            )}
          </>
        )}
        {row.kind === 'task' && (
          <Checkbox checked={required} onChange={(e) => setRequired(e.target.checked)}>
            {c.required}
          </Checkbox>
        )}
      </div>
    </Modal>
  );
}
function ObjectEdit({
  row,
  item,
  close,
  reload,
}: {
  row: WorkRecord;
  item: WorkObject;
  close: () => void;
  reload: () => void;
}) {
  const [note, setNote] = useState(item.meta.note ?? ''),
    [required, setRequired] = useState(item.required),
    action = useWorkAction();
  const [base] = useState(() => revision(row));
  useWorkspaceDialogGuard('work-object-note', { note, required });
  return (
    <Modal
      open
      title={c.objectEdit}
      onCancel={close}
      okText={c.objectSave}
      cancelText={terms.actions.cancel}
      confirmLoading={action.busy}
      onOk={() =>
        void action.run('work.object_update', { ...base, relation_id: item.id, note, required }, () => {
          close();
          reload();
        })
      }
    >
      <div className={styles.stack}>
        {action.feedback}
        <p>{item.title}</p>
        <Checkbox checked={required} onChange={(e) => setRequired(e.target.checked)}>
          {c.required}
        </Checkbox>
        <label>
          {c.checkNote}
          <Input.TextArea
            aria-label={c.checkNote}
            rows={3}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
      </div>
    </Modal>
  );
}
export function ObjectRecord({ item }: { item: WorkObject }) {
  return (
    <>
      <Link to={workHref(item.kind, item.target)}>{item.title}</Link>
      <p>
        {kindLabel(item.kind)} ·{' '}
        {item.meta.historical_reference ? c.historyReference : c.objectRoles[item.role]} ·{' '}
        {statusLabel(item.entity_status)} · V{item.entity_version}
      </p>
      {(item.meta.note || item.summary) && <p>{item.meta.note || item.summary}</p>}
      {item.meta.locator && <p>{item.meta.locator}</p>}
      {item.task_id && (
        <Link to={workHref('task', item.task_id)}>
          {c.fromTask} · {item.task_title}
        </Link>
      )}
    </>
  );
}
export default function WorkObjects({
  row,
  items,
  editable,
  reload,
}: {
  row: WorkRecord;
  items: WorkObject[];
  editable: boolean;
  reload: () => void;
}) {
  const [role, setRole] = useState(''),
    [adding, setAdding] = useState(false),
    [editing, setEditing] = useState<WorkObject>(),
    [removing, setRemoving] = useState<WorkObject>();
  const action = useWorkAction(),
    task = row.kind === 'task',
    visible = items.filter((x) => !role || x.role === role);
  const context = new URLSearchParams({ project_id: task ? (row.payload.project_id ?? '') : row.id });
  if (task) context.set('task_id', row.id);
  return (
    <section className={styles.card}>
      <h2>{task ? c.objects : c.projectObjects}</h2>
      {action.feedback}
      <div className={styles.toolbar}>
        <Select
          aria-label={c.role}
          value={role}
          onChange={setRole}
          options={[
            { value: '', label: c.allObjects },
            ...roleKeys.map((key) => ({ value: key, label: c.objectRoles[key] })),
          ]}
        />
        {editable && (
          <>
            <Button onClick={() => setAdding(true)}>{c.addObject}</Button>
            <Link to={'/materials?upload=1&' + context}>{c.upload}</Link>
            <Link to={'/datasets?upload=1&' + context}>{c.dataset}</Link>
            {row.payload.task_type === 'experience' && (
              <Link to={'/experience?' + context}>{c.experience}</Link>
            )}
          </>
        )}
      </div>
      {!visible.length && <p>{c.noObjects}</p>}
      {visible.map((item) => (
        <article className={styles['object-row']} key={item.id}>
          <ObjectRecord item={item} />
          {item.required && (
            <strong>
              {c.required} · {item.done ? c.checkCount : c.active}
            </strong>
          )}
          {editable && !item.id.startsWith('reference:') && (
            <div className={styles.toolbar}>
              <Button
                disabled={action.busy}
                onClick={() =>
                  void action.run(
                    'work.object_update',
                    { ...revision(row), relation_id: item.id, done: !item.done },
                    reload,
                  )
                }
              >
                {item.done ? c.unmark : c.mark}
              </Button>
              <Button onClick={() => setEditing(item)}>{c.objectEdit}</Button>
              {item.meta.managed_by === 'workspace' && (
                <Button onClick={() => setRemoving(item)}>{c.remove}</Button>
              )}
            </div>
          )}
        </article>
      ))}
      {adding && <AddObject row={row} close={() => setAdding(false)} reload={reload} />}
      {editing && <ObjectEdit row={row} item={editing} close={() => setEditing(undefined)} reload={reload} />}
      {removing && (
        <Modal
          open
          title={c.removeReason}
          onCancel={() => setRemoving(undefined)}
          okText={c.remove}
          cancelText={terms.actions.cancel}
          confirmLoading={action.busy}
          onOk={() =>
            void action.run(
              'work.object_update',
              { ...revision(row), relation_id: removing.id, remove: true },
              () => {
                setRemoving(undefined);
                reload();
              },
            )
          }
        >
          {action.feedback}
          <p>{removing.title}</p>
        </Modal>
      )}
    </section>
  );
}
