import { Button, Checkbox, Input, Steps } from 'antd';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState, useResource } from '../../admin/shared';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
import { DecisionForm, TaskForm, WorkHistory } from './DossierForms';
import WorkObjects from './WorkObjects';
import { c, isDone, revision, statusLabel, taskDisplayTitle, workHref, type WorkDossier } from './model';

function TaskWork({
  data,
  reload,
  refreshing,
}: {
  data: WorkDossier;
  reload: () => void;
  refreshing: boolean;
}) {
  const row = data.entity,
    p = row.payload,
    editable = data.can_edit && ['draft', 'pending', 'active', 'returned'].includes(row.status),
    action = useWorkAction();
  const [draft, setDraft] = useState<{ value: string; version: number }>(),
    [pendingChecks, setPendingChecks] = useState<{ version: number; values: boolean[] }>(),
    [edit, setEdit] = useState(false),
    [decision, setDecision] = useState<keyof typeof c.actionLabels>();
  const saved = p.delivery_note ?? '',
    note = draft?.value ?? saved,
    version = draft?.version ?? row.version;
  useWorkspaceGuard(Boolean(draft && draft.value !== saved));
  const checks = (p.checklist ?? []).map((x) =>
    typeof x === 'string' ? { item: x, done: false, required: true } : x,
  );
  const waiting = pendingChecks?.version === row.version;
  async function save(checkIndex?: number) {
    const checklist =
      checkIndex === undefined
        ? undefined
        : checks.map((x, i) => ({ done: i === checkIndex ? !x.done : !!x.done }));
    if (checklist) setPendingChecks({ version: row.version, values: checklist.map((x) => x.done) });
    let accepted = false;
    await action.run<{ version: number }>(
      'work.task_update',
      { ...revision(row), version, delivery_note: note, checklist },
      (receipt) => {
        accepted = true;
        setDraft((current) =>
          current && current.value !== note ? { ...current, version: receipt.version } : undefined,
        );
        reload();
      },
    );
    if (!accepted) setPendingChecks(undefined);
  }
  const source = p.case_source_ref,
    sourceParams = new URLSearchParams({ chunk: source?.chunk_id ?? '', quote: source?.quote ?? '' });
  const snapshots = p.delivery_snapshot ?? [];
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={taskDisplayTitle(row, data.project ?? undefined)}
          back={{ label: c.work, href: '/work' }}
          lead={p.instruction || row.summary}
          status={statusLabel(row.status)}
          secondaryAction={editable ? { label: c.editTask, onClick: () => setEdit(true) } : undefined}
        />
      }
    >
      <fieldset className={styles['work-controls']} disabled={action.busy || waiting || refreshing}>
        {action.feedback}
        <section className={styles.card}>
          <h2>{data.type?.label ?? c.typesOther}</h2>
          <p>
            {row.id} · V{row.version}
          </p>
          <p>
            {c.assignee} · {p.owner || c.unassigned} · {c.deadline} · {p.due_date || c.noDate}
          </p>
          <div className={styles.toolbar}>
            {data.project && <Link to={workHref('project', data.project.id)}>{data.project.title}</Link>}
            <Link to={'/graph?' + new URLSearchParams({ node: row.id })}>{c.graph}</Link>
            {editable && <Button onClick={() => setDecision('claim')}>{c.actionLabels.claim}</Button>}
          </div>
        </section>
        <Steps
          aria-label={c.taskStatus}
          responsive
          size="small"
          items={[
            { title: c.defined, status: 'finish' },
            {
              title: c.collectCheck,
              status: checks.length && checks.every((x) => x.done) ? 'finish' : editable ? 'process' : 'wait',
            },
            {
              title: c.sent,
              status: ['review', 'approved'].includes(row.status) || isDone(row) ? 'finish' : 'wait',
            },
            {
              title: c.independentReview,
              status:
                row.status === 'approved' || isDone(row)
                  ? 'finish'
                  : row.status === 'review'
                    ? 'process'
                    : 'wait',
            },
            {
              title: c.actionLabels.complete,
              status: isDone(row) ? 'finish' : row.status === 'approved' ? 'process' : 'wait',
            },
          ]}
        />
        {p.return_note && row.status === 'returned' && (
          <section className={styles.card}>
            <h2>{c.returnNote}</h2>
            <p>{p.return_note}</p>
          </section>
        )}
        {(p.task_brief ||
          p.delivery_requirements ||
          source ||
          p.review_boundary ||
          p.reference_knowledge_id) && (
          <section className={styles.card}>
            <h2>{c.background}</h2>
            {p.task_brief && <p className={styles.paragraph}>{p.task_brief}</p>}
            {source && (
              <Link to={workHref('material', source.material_id) + '?' + sourceParams}>
                {c.caseOriginal} · {source.title}
              </Link>
            )}
            {p.delivery_requirements && (
              <>
                <h3>{c.requirements}</h3>
                <p className={styles.paragraph}>{p.delivery_requirements}</p>
              </>
            )}
            {p.review_boundary && (
              <details>
                <summary>{c.boundary}</summary>
                <p>{p.review_boundary}</p>
              </details>
            )}
            {p.reference_knowledge_id && (
              <Link to={workHref('knowledge', p.reference_knowledge_id)}>{c.reference}</Link>
            )}
          </section>
        )}
        {p.source_snapshot && p.target_snapshot && (
          <section className={styles.card}>
            <h2>{c.impact}</h2>
            {p.change_reason && <p>{p.change_reason}</p>}
            {(
              [
                [c.changeSource, p.source_snapshot],
                [c.changeTarget, p.target_snapshot],
              ] as const
            ).map(([label, s]) => (
              <article key={label}>
                <h3>{label}</h3>
                <Link to={workHref(s.kind, s.id)}>{s.title}</Link> · V{s.version}
                {s.summary && <p>{s.summary}</p>}
                {s.status && <p>{statusLabel(s.status)}</p>}
              </article>
            ))}
            {p.scope_note && <p>{p.scope_note}</p>}
          </section>
        )}
        <section className={styles.card}>
          <h2>{c.checks}</h2>
          {data.type?.description && <p>{data.type.description}</p>}
          {data.legacy && <p>{c.historicTask}</p>}
          <p>
            {c.checkCount} {checks.filter((x) => x.done).length} / {checks.length}
          </p>
          <div className={styles.stack}>
            {checks.map((x, i) => (
              <Checkbox
                key={i}
                checked={waiting ? pendingChecks.values[i] : !!x.done}
                disabled={!editable || action.busy || waiting}
                onChange={() => void save(i)}
              >
                {x.item}
                {x.required === false ? '' : ' · ' + c.required}
              </Checkbox>
            ))}
          </div>
        </section>
        <WorkObjects row={row} items={data.objects} editable={editable} reload={reload} />
        <section className={styles.card}>
          <h2>{c.outcome}</h2>
          {editable ? (
            <>
              <Input.TextArea
                aria-label={c.outcome}
                rows={5}
                value={note}
                onChange={(e) => setDraft({ value: e.target.value, version })}
              />
              <Button
                aria-label={c.saveDelivery}
                aria-busy={action.busy && !waiting}
                disabled={!draft || note === saved}
                onClick={() => void save()}
              >
                {c.saveDelivery}
              </Button>
            </>
          ) : (
            <p className={styles.paragraph}>{saved}</p>
          )}
          {p.review_note && (
            <>
              <h3>{c.reviewNote}</h3>
              <p>{p.review_note}</p>
              <p>
                {p.reviewer} · {p.reviewed_at?.slice(0, 16).replace('T', ' ')}
              </p>
            </>
          )}
        </section>
        {snapshots.length > 0 && (
          <section className={styles.card}>
            <h2>{c.submission}</h2>
            <p>{p.submitted_at?.slice(0, 16).replace('T', ' ')}</p>
            <ul>
              {snapshots.map((s) => (
                <li key={s.id + '/' + s.role}>
                  <Link to={workHref(s.kind, s.id)}>{s.title}</Link> · V{s.version}
                </li>
              ))}
            </ul>
          </section>
        )}
        <section className={styles.card}>
          <h2>{c.reviewTitle}</h2>
          {editable && !!data.missing?.length && (
            <>
              <h3>{c.missing}</h3>
              <ul>
                {data.missing.map((v, i) => (
                  <li key={i}>{v}</li>
                ))}
              </ul>
            </>
          )}
          {row.status === 'review' && !data.can_review && <p>{c.reviewWait}</p>}
          <div className={styles.toolbar}>
            {editable && (
              <Button type="primary" onClick={() => setDecision('submit')}>
                {c.actionLabels.submit}
              </Button>
            )}
            {data.can_review && row.status === 'review' && (
              <Button type="primary" onClick={() => setDecision('approve')}>
                {c.actionLabels.approve}
              </Button>
            )}
            {data.can_review && ['review', 'approved'].includes(row.status) && (
              <Button onClick={() => setDecision('return')}>{c.actionLabels.return}</Button>
            )}
            {data.can_edit && row.status === 'approved' && (
              <Button type="primary" onClick={() => setDecision('complete')}>
                {c.actionLabels.complete}
              </Button>
            )}
            {data.can_edit && !editable && (isDone(row) || ['review', 'approved'].includes(row.status)) && (
              <Button onClick={() => setDecision('revise')}>{c.actionLabels.revise}</Button>
            )}
          </div>
        </section>
        <WorkHistory data={data} />
      </fieldset>
      {edit && <TaskForm data={data} close={() => setEdit(false)} done={reload} />}
      {decision && (
        <DecisionForm
          row={decision === 'submit' ? { ...row, version } : row}
          action={decision}
          note={note}
          close={() => setDecision(undefined)}
          done={() => {
            if (decision === 'submit') setDraft(undefined);
            reload();
          }}
        />
      )}
    </PageLayout>
  );
}
export default function TaskDossier() {
  const { id = '' } = useParams(),
    query = useResource<WorkDossier>('/tasks/' + encodeURIComponent(id) + '/workspace');
  return !query.data || query.error ? (
    <PageLayout variant="archive" header={<PageHeader title={c.taskDetail} />}>
      <ResourceState error={query.error} reload={query.reload} />
    </PageLayout>
  ) : (
    <TaskWork key={id} data={query.data} reload={query.reload} refreshing={query.refreshing} />
  );
}
