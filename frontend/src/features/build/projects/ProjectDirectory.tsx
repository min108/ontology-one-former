import { Input, Select } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import { useBuildIdentity } from '../shared';
import layout from '../Build.module.css';
import { c, isDone, sourceLabel, statusLabel, useCatalog, useCatalogFilters, type WorkRecord } from './model';
import NewProject from './NewProject';

function ProjectSummary({ row, tasks }: { row: WorkRecord; tasks: WorkRecord[] }) {
  const info = row.payload,
    summary = info.organizing_summary;
  const done = tasks.filter(isDone).length;
  const href = '/projects/' + encodeURIComponent(row.id);
  return (
    <article className={layout.card}>
      <h2>
        <Link to={href}>{row.title}</Link>
      </h2>
      <p>
        {info.project_mode === 'special_review' ? c.special : info.topic_label || row.domain}
        {' · '}
        {sourceLabel(row.source_kind)}
        {' · '}
        {statusLabel(row.status)}
      </p>
      {row.summary && <p>{row.summary}</p>}
      <p>
        {info.owner || c.ownerPending} · {info.work_period || info.due_date || info.period || c.continued}
      </p>
      {summary ? (
        <>
          <p>
            {c.materialCount} {summary.material_count} · {c.matterCount} {summary.matter_count} ·{' '}
            {c.candidateCount} {summary.candidates}
          </p>
          <p>
            {c.checkedMatters} {summary.matters_checked} / {summary.matter_count}
            {info.original_work_status && ' · ' + info.original_work_status}
            {!!info.delivery_version && ' · ' + c.edition + ' V' + info.delivery_version}
          </p>
        </>
      ) : (
        <p>
          {c.progress} {tasks.length ? Math.round((100 * done) / tasks.length) : 0}% · {c.completed} {done} /{' '}
          {tasks.length}
        </p>
      )}
    </article>
  );
}

export default function ProjectDirectory() {
  const query = useCatalog(),
    { params, change } = useCatalogFilters(),
    allowed = useBuildIdentity().canEdit;
  const [creating, setCreating] = useState(false);
  const data = query.data;
  const mode = params.get('mode') ?? '',
    domain = params.get('domain') ?? '',
    status = params.get('status') ?? '',
    source = params.get('source') ?? '',
    search = params.get('q') ?? '';
  const projects = data?.projects ?? [],
    tasks = data?.tasks ?? [];
  const co = projects.filter((p) => p.payload.project_mode !== 'special_review').length;
  const searched = projects.filter(
    (p) =>
      (!mode || (p.payload.project_mode || 'co_build') === mode) &&
      (!domain || p.domain === domain) &&
      [p.title, p.summary, p.payload.owner].join(' ').includes(search),
  );
  const filtered = searched.filter(
    (row) => (!source || row.source_kind === source) && (!status || row.status === status),
  );
  const options = (values: string[], label: (v: string) => string, count: (v: string) => number) =>
    Array.from(new Set(values)).map((value) => ({ value, label: label(value) + ' (' + count(value) + ')' }));
  const byProject = new Map<string, WorkRecord[]>();
  for (const task of tasks) {
    if (!task.payload.project_id) continue;
    const group = byProject.get(task.payload.project_id) ?? [];
    group.push(task);
    byProject.set(task.payload.project_id, group);
  }
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={c.projects}
          primaryAction={allowed ? { label: c.new, onClick: () => setCreating(true) } : undefined}
        />
      }
    >
      {!data || query.error ? (
        <ResourceState error={query.error} reload={query.reload} />
      ) : (
        <>
          <p>
            {c.co} {co} · {c.specialRecords} {projects.length - co} ·{' '}
            <Link to="/work">
              {c.openTasks} {tasks.filter((t) => !isDone(t)).length}
            </Link>{' '}
            · {c.archived} {projects.filter(isDone).length}
          </p>
          <div className={layout.toolbar}>
            <Input.Search
              className={layout.search}
              aria-label={c.searchProjects}
              placeholder={c.searchProjects}
              allowClear
              value={search}
              onChange={(e) => change('q', e.target.value)}
            />
            <Select
              aria-label={c.mode}
              value={mode}
              onChange={(v) => change('mode', v)}
              options={[
                { value: '', label: c.allProjects + ' (' + projects.length + ')' },
                { value: 'co_build', label: c.co + ' (' + co + ')' },
                { value: 'special_review', label: c.special + ' (' + (projects.length - co) + ')' },
              ]}
            />
            <Select
              aria-label={c.domain}
              value={domain}
              onChange={(v) => change('domain', v)}
              options={[
                { value: '', label: c.allDomains },
                ...Array.from(new Set(projects.map((p) => p.domain)))
                  .filter(Boolean)
                  .map((v) => ({ value: v, label: v })),
              ]}
            />
            <Select
              aria-label={c.status}
              value={status}
              onChange={(v) => change('status', v)}
              options={[
                {
                  value: '',
                  label:
                    c.allStatuses +
                    ' (' +
                    searched.filter((p) => !source || p.source_kind === source).length +
                    ')',
                },
                ...options(
                  searched.map((p) => p.status),
                  statusLabel,
                  (s) =>
                    searched.filter((p) => p.status === s && (!source || p.source_kind === source)).length,
                ),
              ]}
            />
            <Select
              aria-label={c.source}
              value={source}
              onChange={(v) => change('source', v)}
              options={[
                {
                  value: '',
                  label:
                    c.allSources + ' (' + searched.filter((p) => !status || p.status === status).length + ')',
                },
                ...options(
                  searched.map((p) => p.source_kind),
                  sourceLabel,
                  (v) =>
                    searched.filter((p) => p.source_kind === v && (!status || p.status === status)).length,
                ),
              ]}
            />
          </div>
          <p aria-live="polite">{c.count.replace('{count}', String(filtered.length))}</p>
          {filtered.length ? (
            <div className={layout.stack}>
              {filtered.map((row) => (
                <ProjectSummary key={row.id} row={row} tasks={byProject.get(row.id) ?? []} />
              ))}
            </div>
          ) : (
            <p>{c.projectEmpty}</p>
          )}
        </>
      )}
      {creating && <NewProject initialMode={mode} close={() => setCreating(false)} />}
    </PageLayout>
  );
}
