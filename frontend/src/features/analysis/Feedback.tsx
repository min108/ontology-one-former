import { useState } from 'react';
import { Alert, Button, Input, Select } from 'antd';
import { Link } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../ui';
import { useRead } from '../ontology/objects/model';
import { ResourceState } from '../admin/shared';
import { useSessionStore } from '../../state/session';
import { c, useWorkAction } from '../build/workbenches/shared';
import s from '../build/Build.module.css';

const kinds = {
  useful: c.r9_useful,
  gap_definition: c.r9_gap_definition,
  gap_data: c.r9_gap_data,
  gap_rule: c.r9_gap_rule,
  counter_example: c.r9_counter_example,
  error: c.r9_error,
  outdated: c.r9_outdated,
  suggestion: c.r9_suggestion,
};
const statuses = {
  open: c.r9_open,
  resolved: c.r9_resolved,
  dismissed: c.r9_dismissed,
  converted: c.r9_converted,
};
const eventKinds = {
  qa: c.r9_qa,
  analysis: c.r9_analysis_event,
  check_run: c.r9_check_run,
  artifact: c.r9_artifact,
  feedback: c.r9_feedback_list,
  cq_saved: c.r9_cq_saved,
};
const opts = (obj: Record<string, string>) => Object.entries(obj).map(([value, label]) => ({ value, label }));
export function FeedbackForm({
  source,
}: {
  source: { artifact_id?: string; run_id?: string; conversation_id?: string };
}) {
  const op = useWorkAction(),
    [kind, setKind] = useState('gap_definition'),
    [title, setTitle] = useState(''),
    [detail, setDetail] = useState(''),
    [done, finish] = useState(false);
  return (
    <details className={s.card}>
      <summary>{c.r9_feedback}</summary>
      {op.feedback}
      {done ? (
        <p role="status">
          {c.r9_submitted} · <Link to="/govern/feedback">{c.r9_feedback_result}</Link>
        </p>
      ) : (
        <>
          <label>
            {c.r9_kind}
            <Select aria-label={c.r9_kind} value={kind} options={opts(kinds)} onChange={setKind} />
          </label>
          <label>
            {c.r9_submit_title}
            <Input value={title} maxLength={240} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label>
            {c.r9_comment}
            <Input.TextArea value={detail} maxLength={2500} onChange={(e) => setDetail(e.target.value)} />
          </label>
          <Button
            disabled={!title.trim()}
            loading={op.busy}
            onClick={() =>
              void op.run('feedback.report_gap', { ...source, kind, title, detail }, () => finish(true))
            }
          >
            {c.r9_feedback_action}
          </Button>
        </>
      )}
    </details>
  );
}
type Item = {
  id: string;
  title: string;
  detail: string;
  type: keyof typeof kinds;
  status: keyof typeof statuses;
  version: number;
  times_reported: number;
  changeset_id?: string;
  dismiss_reason?: string;
};
function Issue({ item, manage, refresh }: { item: Item; manage: boolean; refresh: () => void }) {
  const [reason, setReason] = useState(''),
    [element, setElement] = useState(''),
    op = useWorkAction();
  function handle(next: string) {
    const data = { id: item.id, version: item.version, reason };
    void op.run(
      next === 'convert' ? 'feedback.convert' : 'feedback.close',
      {
        ...data,
        ...(next === 'convert' ? {} : { outcome: next, ...(element ? { element_id: element } : {}) }),
      },
      refresh,
    );
  }
  return (
    <article className={s.card}>
      <h2>{item.title}</h2>
      <p>
        {kinds[item.type]} · {statuses[item.status]} · {c.r9_times} {item.times_reported}
      </p>
      <p>{item.detail}</p>
      {item.dismiss_reason && (
        <p>
          {c.r9_reason} · {item.dismiss_reason}
        </p>
      )}
      {item.changeset_id && (
        <Link to={'/build/changesets/' + encodeURIComponent(item.changeset_id)}>{c.r9_changeset}</Link>
      )}
      {manage && item.status === 'open' && (
        <>
          <label>
            {c.r9_reason}
            <Input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <label>
            {c.r9_element}
            <Input value={element} onChange={(e) => setElement(e.target.value)} />
          </label>
          <div className={s.actions}>
            {[
              ['convert', c.r9_convert],
              ['resolved', c.r9_resolve],
              ['dismissed', c.r9_dismiss],
            ].map(([id, label]) => (
              <Button
                key={id}
                disabled={!reason.trim() || (id === 'resolved' && !element)}
                loading={op.busy}
                onClick={() => handle(id)}
              >
                {label}
              </Button>
            ))}
          </div>
        </>
      )}
      {op.feedback}
    </article>
  );
}
export function FeedbackPage() {
  const data = useRead<{ items: Item[] }>('feedback.list', {}),
    manage = useSessionStore((v) => v.permission_keys.includes('build.edit')) || false;
  return (
    <PageLayout variant="list" header={<PageHeader title={c.r9_feedback_list} />}>
      {data.error ? (
        <ResourceState error={data.error.message} reload={() => void data.refetch()} />
      ) : (
        <>
          {!data.data?.items.length && <p>{c.r9_empty}</p>}
          {data.data?.items.map((item) => (
            <Issue key={item.id} item={item} manage={manage} refresh={() => void data.refetch()} />
          ))}
        </>
      )}
    </PageLayout>
  );
}
type Past = {
  id: string;
  title: string;
  event_type: keyof typeof eventKinds;
  occurred_at: string;
  result: {
    artifact_id?: string;
    conversation_id?: string;
    feedback_id?: string;
    receipt_id?: string;
    status?: keyof typeof statuses;
  };
};
export function EventsPage() {
  const [kind, setKind] = useState(''),
    q = useRead<{ items: Past[] }>('event.list', kind ? { kind } : {});
  return (
    <PageLayout variant="list" header={<PageHeader title={c.r9_events} />}>
      <label>
        {c.r9_type}
        <Select
          aria-label={c.r9_type}
          value={kind}
          options={[{ value: '', label: c.r9_all }, ...opts(eventKinds)]}
          onChange={setKind}
        />
      </label>
      {q.error && <Alert type="error" title={q.error.message} />}
      <ol className={s.card}>
        {q.data?.items.map((e) => {
          const v = e.result,
            to = v.artifact_id
              ? '/apply/artifacts/' + encodeURIComponent(v.artifact_id)
              : v.feedback_id
                ? '/govern/feedback'
                : v.conversation_id
                  ? '/apply/assistant?conversation=' + encodeURIComponent(v.conversation_id)
                  : '';
          return (
            <li key={e.id}>
              <time>{e.occurred_at.slice(0, 16).replace('T', ' ')}</time> · {eventKinds[e.event_type]} ·{' '}
              {to ? <Link to={to}>{e.title}</Link> : e.title} {v.status && statuses[v.status]}
            </li>
          );
        })}
      </ol>
      {q.data && !q.data.items.length && <p>{c.r9_empty}</p>}
    </PageLayout>
  );
}
