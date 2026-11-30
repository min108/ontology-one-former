import { Input, Select } from 'antd';
import { Link } from 'react-router-dom';
import { PageHeader, PageLayout, SplitView } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import {
  c,
  isDone,
  statusLabel,
  taskDisplayTitle,
  useCatalog,
  useCatalogFilters,
  type WorkRecord,
} from './model';
import layout from '../Build.module.css';

const states = [
  ['active', c.active],
  ['review', c.review],
  ['returned', c.return],
  ['approved', c.approved],
  ['done', c.closed],
  ['all', c.all],
];
function inState(task: WorkRecord, group: string) {
  if (group === 'all') return true;
  if (group === 'active') return !isDone(task);
  if (group === 'done') return isDone(task);
  return task.status === group;
}
function priority(row: WorkRecord) {
  return (
    row.payload.priority_label ||
    c.priorityNames[row.payload.priority as keyof typeof c.priorityNames] ||
    c.priorityNames.normal
  );
}
function TaskSummary({
  task,
  project,
  category,
}: {
  task: WorkRecord;
  project?: WorkRecord;
  category: string;
}) {
  const p = task.payload,
    href = '/tasks/' + encodeURIComponent(task.id);
  const checks = (p.checklist ?? []).map((item) => (typeof item === 'string' ? { item, done: false } : item));
  return (
    <article className={layout.card}>
      <h2>
        <Link to={href}>{taskDisplayTitle(task, project)}</Link>
      </h2>
      <p>
        {statusLabel(task.status)} · {p.business_activity || category} · {priority(task)}
        {task.source_kind === 'demo' && ' · ' + c.demo}
      </p>
      <p>{p.instruction || task.summary}</p>
      <dl className={layout.metadata}>
        <dt>{c.assignee}</dt>
        <dd>{p.owner || c.unassigned}</dd>
        <dt>{c.deadline}</dt>
        <dd>{p.due_date || c.noDate}</dd>
        {project && (
          <>
            <dt>{c.taskProject}</dt>
            <dd>
              <Link to={'/projects/' + encodeURIComponent(project.id)}>{project.title}</Link>
            </dd>
          </>
        )}
      </dl>
      {p.task_brief && (
        <>
          <h3>{c.background}</h3>
          <p>{p.task_brief}</p>
        </>
      )}
      {checks.length > 0 && (
        <>
          <h3>{c.checklist}</h3>
          <p>
            {c.checkCount} {checks.filter((v) => v.done).length} / {checks.length}
          </p>
          <ul>
            {checks.map((v, i) => (
              <li key={i}>
                {v.done ? '✓ ' : '○ '}
                {v.item}
              </li>
            ))}
          </ul>
        </>
      )}
      {p.delivery_requirements && (
        <>
          <h3>{c.requirements}</h3>
          <p>{p.delivery_requirements}</p>
        </>
      )}
      {p.reference_knowledge_id && (
        <Link to={'/assets/' + encodeURIComponent(p.reference_knowledge_id)}>{c.reference}</Link>
      )}
      {p.return_note && (
        <>
          <h3>{c.returnNote}</h3>
          <p>{p.return_note}</p>
        </>
      )}
      {p.delivery_note && (
        <>
          <h3>{c.deliveryNote}</h3>
          <p>{p.delivery_note}</p>
        </>
      )}
      <Link to={href}>{c.taskDetail}</Link>
    </article>
  );
}

export default function WorkDesk() {
  const query = useCatalog(),
    { params, change } = useCatalogFilters();
  const data = query.data;
  const type = params.get('type') ?? '',
    status = params.get('status') ?? 'active',
    search = params.get('q') ?? '',
    requested = params.get('task');
  const rows = [...(data?.tasks ?? [])].sort(
    (a, b) =>
      Number(a.source_kind === 'demo') - Number(b.source_kind === 'demo') ||
      (a.payload.workbench_order ?? 10000) - (b.payload.workbench_order ?? 10000),
  );
  const projects = new Map(data?.projects.map((p) => [p.id, p])),
    types = new Map(data?.types.map((t) => [t.value, t.label]));
  const parent = (t: WorkRecord) => projects.get(t.payload.project_id ?? '');
  const category = (t: WorkRecord) => types.get(t.payload.task_type ?? '') ?? c.typesOther;
  const searched = rows.filter(
    (t) =>
      (!type || t.payload.task_type === type) &&
      [t.title, t.summary, t.payload.owner, t.payload.business_theme, t.payload.task_brief, parent(t)?.title]
        .join(' ')
        .includes(search),
  );
  const filtered = searched.filter((r) => inState(r, status));
  const selected = filtered.find((r) => r.id === requested) ?? filtered[0];
  return (
    <PageLayout
      variant="workbench"
      header={<PageHeader title={c.work} extra={<Link to="/projects">{c.throughProject}</Link>} />}
    >
      {!data || query.error ? (
        <ResourceState error={query.error} reload={query.reload} />
      ) : (
        <>
          <p>
            {c.openTasks} {rows.filter((r) => !isDone(r)).length} · {c.inReview}{' '}
            {rows.filter((r) => r.status === 'review').length}
            {' · '}
            {c.returned} {rows.filter((r) => r.status === 'returned').length} · {c.done}{' '}
            {rows.filter(isDone).length}
          </p>
          <div className={layout.toolbar}>
            <Input.Search
              className={layout.search}
              aria-label={c.searchTasks}
              placeholder={c.searchTasks}
              allowClear
              value={search}
              onChange={(e) => change('q', e.target.value)}
            />
            <Select
              aria-label={c.type}
              value={type}
              onChange={(v) => change('type', v)}
              options={[
                { value: '', label: c.allTypes + ' (' + rows.length + ')' },
                ...data.types.map(({ value, label }) => ({
                  value,
                  label: label + ' (' + rows.filter((r) => r.payload.task_type === value).length + ')',
                })),
              ]}
            />
            <Select
              aria-label={c.taskStatus}
              value={status}
              onChange={(v) => change('status', v)}
              options={states.map(([value, label]) => ({
                value,
                label: label + ' (' + searched.filter((r) => inState(r, value)).length + ')',
              }))}
            />
          </div>
          <SplitView
            list={
              <section className={layout.stack}>
                <h2>{c.taskHeading}</h2>
                <p aria-live="polite">{c.count.replace('{count}', String(filtered.length))}</p>
                {filtered.map((row) => (
                  <button
                    type="button"
                    key={row.id}
                    className={layout.pick}
                    aria-current={row.id === selected?.id}
                    onClick={() => change('task', row.id)}
                  >
                    <strong>{taskDisplayTitle(row, parent(row))}</strong>
                    <span>
                      {row.payload.business_theme || category(row)} · {priority(row)} ·{' '}
                      {statusLabel(row.status)}
                    </span>
                    <span>{row.summary}</span>
                    <span>
                      {row.payload.owner || c.unassigned} · {row.payload.due_date || c.noDate}
                    </span>
                  </button>
                ))}
                {!filtered.length && <p>{c.taskEmpty}</p>}
              </section>
            }
          >
            {selected ? (
              <TaskSummary task={selected} project={parent(selected)} category={category(selected)} />
            ) : (
              <p>{c.taskPick}</p>
            )}
          </SplitView>
          <nav className={layout.actions} aria-label={c.work}>
            <Link to="/materials">{c.sourceStart}</Link>
            <Link to="/projects">{c.throughProject}</Link>
            <Link to="/maintenance">{c.maintenance}</Link>
          </nav>
        </>
      )}
    </PageLayout>
  );
}
