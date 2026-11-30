import { Alert, Button, Input, Modal, Select } from 'antd';
import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import { api as runPlan } from '@legacy/api';
import { useHarnessResultRestore } from '@legacy/components/LegacyHarnessConversation';
import { useWorkspaceInstructionGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState, useResource } from '../../admin/shared';
import { useLifetime } from '../shared';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
import { DecisionForm, ProjectForm, TaskForm, WorkHistory } from './DossierForms';
import WorkObjects, { ObjectRecord } from './WorkObjects';
import {
  c,
  isDone,
  outputLines,
  sourceLabel,
  statusLabel,
  taskDisplayTitle,
  useCatalogFilters,
  workHref,
  type WorkDossier,
  type Suggestion,
} from './model';

function validSuggestion(value: unknown): value is Suggestion {
  return (
    !!value &&
    typeof value === 'object' &&
    'title' in value &&
    typeof value.title === 'string' &&
    'instruction' in value &&
    typeof value.instruction === 'string' &&
    'task_type' in value &&
    typeof value.task_type === 'string' &&
    (!('rationale' in value) || typeof value.rationale === 'string')
  );
}
function ProjectWork({ data, reload }: { data: WorkDossier; reload: () => void }) {
  const { entity: row } = data,
    p = row.payload,
    nav = useNavigate(),
    { params, change } = useCatalogFilters();
  const [dialog, setDialog] = useState(''),
    [choice, setChoice] = useState<Suggestion>(),
    [plans, setPlans] = useState<Suggestion[]>([]);
  const [question, setQuestion] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    life = useLifetime();
  const migrate = useWorkAction();
  const commit = useWorkspaceInstructionGuard(question, 'project_plan', row.id);
  useHarnessResultRestore(
    'project_plan',
    (result, run) => {
      if (Array.isArray(result?.tasks)) {
        setPlans(result.tasks.filter(validSuggestion));
        setDialog('plan');
        setQuestion(run.instruction || '');
        commit(run.instruction || '');
      }
    },
    row.id,
  );
  async function generate() {
    if (busy) return;
    setBusy(true);
    setError('');
    const signal = life.current?.signal;
    try {
      const result = await runPlan<{ tasks: unknown[] }>(
        '/projects/' + encodeURIComponent(row.id) + '/plan',
        { method: 'POST', signal, body: JSON.stringify({ instruction: question }) },
      );
      if (!signal?.aborted) {
        commit(question);
        setPlans(result.tasks.filter(validSuggestion));
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : terms.labels.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  const tasks = data.tasks ?? [],
    filter = params.get('task_type') ?? '',
    visible = tasks.filter((t) => !filter || t.payload.task_type === filter),
    done = tasks.filter(isDone).length;
  const editable = data.can_edit && !isDone(row),
    outputs = outputLines(p.expected_outputs),
    close = () => setDialog('');
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={row.title}
          back={{ label: c.projects, href: '/projects' }}
          lead={p.objective || row.summary}
          status={statusLabel(row.status)}
          primaryAction={
            editable
              ? {
                  label: c.split,
                  onClick: () => {
                    setChoice(undefined);
                    setDialog('task');
                  },
                }
              : undefined
          }
          secondaryAction={editable ? { label: c.arrange, onClick: () => setDialog('edit') } : undefined}
        />
      }
    >
      <div className={styles.stack}>
        <section className={styles.card}>
          <h2>{c.projectInfo}</h2>
          {data.scenario_id ? (
            <Link to={'/build/scenarios/' + encodeURIComponent(data.scenario_id)}>{c.openScene}</Link>
          ) : (
            data.can_edit &&
            !isDone(row) && (
              <Button onClick={() => setDialog('migrate')}>{terms.labels.r6_migrate_action}</Button>
            )
          )}
          <p>
            {p.topic_label || row.domain} · {sourceLabel(row.source_kind)} · {row.id} · V{row.version}
          </p>
          <p>
            {c.organizer} · {p.owner || c.ownerPending} · {c.due} · {p.due_date || p.period || c.continued}
          </p>
          {p.scope && (
            <>
              <h3>{c.scope}</h3>
              <p className={styles.paragraph}>{p.scope}</p>
            </>
          )}
          {outputs.length > 0 && (
            <>
              <h3>{c.outputs}</h3>
              <ul>
                {outputs.map((value, i) => (
                  <li key={i}>{value}</li>
                ))}
              </ul>
            </>
          )}
          <Link to={'/graph?' + new URLSearchParams({ node: row.id })}>{c.graph}</Link>
        </section>
        <section className={styles.card} id="tasks">
          <h2>{c.taskGroup}</h2>
          <p>
            {c.done} {done} / {tasks.length} · {data.progress ?? 0}%
          </p>
          <div className={styles.toolbar}>
            <Select
              aria-label={c.type}
              value={filter}
              onChange={(v) => change('task_type', v)}
              options={[
                { value: '', label: c.allTypes },
                ...data.types.map((t) => ({ value: t.value, label: t.label })),
              ]}
            />
            {editable && <Button onClick={() => setDialog('plan')}>{c.plan}</Button>}
          </div>
          {visible.length ? (
            <ul>
              {visible.map((t) => (
                <li key={t.id}>
                  <Link to={workHref('task', t.id)}>{taskDisplayTitle(t, row)}</Link>
                  <p>
                    {statusLabel(t.status)} · {t.payload.owner || c.unassigned} ·{' '}
                    {t.payload.due_date || c.noDate}
                  </p>
                  {t.payload.instruction && <p>{t.payload.instruction}</p>}
                </li>
              ))}
            </ul>
          ) : (
            <p>{c.taskEmptyProject}</p>
          )}
        </section>
        <WorkObjects row={row} items={data.objects} editable={editable} reload={reload} />
        {!!data.task_objects?.length && (
          <section className={styles.card}>
            <h2>{c.inherited}</h2>
            {data.task_objects.map((item) => (
              <article key={item.task_id + '-' + item.id}>
                <ObjectRecord item={item} />
              </article>
            ))}
          </section>
        )}
        <section className={styles.card}>
          <h2>{c.archiveGroup}</h2>
          {p.archive_note && (
            <p>
              {c.archiveNote} · {p.archive_note}
            </p>
          )}
          {data.can_edit && (
            <Button
              disabled={!isDone(row) && (!tasks.length || done < tasks.length)}
              onClick={() => setDialog(isDone(row) ? 'reopenProject' : 'archive')}
            >
              {isDone(row) ? c.reopenProject : c.archiveAction}
            </Button>
          )}
          {!isDone(row) && (!tasks.length || done < tasks.length) && <p>{c.archiveHint}</p>}
        </section>
        <WorkHistory data={data} />
      </div>
      {dialog === 'migrate' && (
        <Modal
          open
          title={terms.labels.r6_migrate_title}
          onCancel={close}
          okText={terms.labels.r6_confirm_action}
          cancelText={terms.actions.cancel}
          confirmLoading={migrate.busy}
          onOk={() =>
            void migrate.run<{ scenario_id: string }>(
              'scenario.migrate_project',
              { project_id: row.id, version: row.version },
              ({ scenario_id }) => {
                close();
                void nav('/build/scenarios/' + encodeURIComponent(scenario_id));
              },
            )
          }
        >
          {migrate.feedback}
          <p>{row.title}</p>
          <p>{terms.labels.r6_migrate_impact}</p>
        </Modal>
      )}
      {dialog === 'edit' && <ProjectForm row={row} close={close} done={reload} />}
      {dialog === 'task' && (
        <TaskForm data={data} initial={choice} close={close} done={(id) => void nav(workHref('task', id))} />
      )}
      {(dialog === 'archive' || dialog === 'reopenProject') && (
        <DecisionForm row={row} action={dialog} close={close} done={reload} />
      )}
      {dialog === 'plan' && (
        <Modal open title={c.plan} onCancel={close} footer={null}>
          <div className={styles.stack}>
            <p>{c.planReview}</p>
            <label>
              {c.planQuestion}
              <Input.TextArea
                aria-label={c.planQuestion}
                rows={3}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
              />
            </label>
            {editable && (
              <Button loading={busy} onClick={() => void generate()}>
                {plans.length ? c.planAgain : c.planRun}
              </Button>
            )}
            {error && <Alert type="error" role="alert" title={error} />}
            {plans.map((plan, i) => (
              <section key={i} className={styles.card}>
                <h3>{plan.title}</h3>
                <p>{plan.instruction}</p>
                {plan.rationale && <p>{plan.rationale}</p>}
                {editable && (
                  <Button
                    onClick={() => {
                      setChoice(plan);
                      setDialog('task');
                    }}
                  >
                    {c.adopt}
                  </Button>
                )}
              </section>
            ))}
          </div>
        </Modal>
      )}
    </PageLayout>
  );
}
export default function ProjectDossier() {
  const { id = '' } = useParams(),
    location = useLocation(),
    query = useResource<WorkDossier>('/projects/' + encodeURIComponent(id) + '/workspace');
  if (!query.data || query.error)
    return (
      <PageLayout variant="archive" header={<PageHeader title={c.projectInfo} />}>
        <ResourceState error={query.error} reload={query.reload} />
      </PageLayout>
    );
  if (query.data.entity.payload.project_mode === 'special_review')
    return (
      <Navigate replace to={'/build/specials/' + encodeURIComponent(id) + location.search + location.hash} />
    );
  return <ProjectWork data={query.data} reload={query.reload} />;
}
