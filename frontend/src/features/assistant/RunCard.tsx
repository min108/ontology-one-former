import { Link } from 'react-router-dom';
import { Button } from 'antd';
import { terms } from '../../i18n/zh-CN';
import { ConfirmCard } from '../../ui/ConfirmCard';
import { labels, nameOf, routeFor, scalar, type Run, type Tool, type Value } from './model';
import styles from './Workspace.module.css';
const c = terms.labels;
export function RunCard({
  run,
  tools,
  decide,
  renew,
  busy,
}: {
  run: Run;
  tools: Tool[];
  decide: (id: string, choice: string) => void;
  renew: (id: string) => void;
  busy: boolean;
}) {
  const title = (id?: string) => tools.find((t) => t.id === id)?.title || id || '';
  return (
    <section id={'turn-' + run.id} className={styles.run} aria-label={c.r7_processing}>
      <details>
        <summary>{(labels[run.status] || run.status) + ' · ' + run.steps.length + ' ' + c.r7_steps}</summary>
        <ol>
          {run.steps.map((s) => (
            <li key={s.id}>
              {s.title} · {labels[s.status] || s.status}
            </li>
          ))}
        </ol>
        {run.stage_message}
      </details>
      {run.actions
        .filter((a) => a.status === 'pending')
        .map((a) => (
          <ConfirmCard
            title={c.r7_confirm_title}
            key={a.id}
            level={a.level}
            summary={title(a.capability_id)}
            impact={
              a.impact
                ? [
                    nameOf('direct') + ' ' + a.impact.direct,
                    nameOf('indirect') + ' ' + a.impact.indirect,
                    nameOf('dependent_modules') + ' ' + a.impact.dependent_modules,
                    a.impact.truncated ? c.r12_impact_limited : '',
                    a.impact_changed ? c.r12_impact_changed : '',
                  ]
                    .filter(Boolean)
                    .join(' · ')
                : a.level === 'L2'
                  ? c.r7_state_impact
                  : c.r7_draft_impact
            }
            confirmDisabled={!!a.impact_changed}
            gates={Object.entries(a.arguments || {}).flatMap(([k, v]) =>
              k === 'entrypoint_edit' && v && typeof v === 'object' && !Array.isArray(v)
                ? ['version', 'before', 'after', 'reason'].map((key) => nameOf(key) + ' · ' + scalar(v[key]))
                : [nameOf(k) + ' · ' + scalar(v)],
            )}
            onConfirm={() => decide(a.id, 'confirm')}
            onCancel={() => decide(a.id, 'reject')}
            confirmLabel={c.r7_confirm}
            busy={busy}
          />
        ))}
      {run.actions
        .filter((action) => action.status === 'expired')
        .map((action) => (
          <div key={action.id}>
            {action.renewed_run_id ? (
              <a href={'#turn-' + action.renewed_run_id}>{c.r12_renewed_step}</a>
            ) : action.renewable ? (
              <Button onClick={() => renew(action.id)} disabled={busy}>
                {c.r12_renew_step}
              </Button>
            ) : null}
          </div>
        ))}
      {run.receipts.map((r) => {
        const data = r.summary || {},
          items = Array.isArray(data.items)
            ? data.items.filter(
                (row) => row && typeof row === 'object' && !Array.isArray(row) && Object.keys(row).length > 0,
              )
            : [],
          counts =
            typeof data.counts === 'object' && data.counts !== null && !Array.isArray(data.counts)
              ? data.counts
              : {};
        const resultId = [data.changeset_id, data.scenario_id, data.id, data.material_id, data.run_id].find(
          (v): v is string => typeof v === 'string',
        );
        const numbers = Object.entries({ ...data, ...counts }).filter(
          ([key, v]) =>
            !['id', 'items', 'counts', 'receipt'].includes(key) && ['number', 'boolean'].includes(typeof v),
        );
        return (
          <section className={styles.receipt} key={r.id}>
            <strong>{r.status === 'unavailable' ? c.r7_unavailable : title(r.capability)}</strong>
            {r.status !== 'unavailable' && (
              <>
                {typeof data.question === 'string' && <p>{data.question}</p>}
                {typeof data.next === 'string' && <p>{data.next}</p>}
                <div className={styles.facts}>
                  {numbers.map(([k, v]) => (
                    <span key={k}>
                      {nameOf(k)} <b>{scalar(v)}</b>
                    </span>
                  ))}
                </div>
                {items.length > 0 && (
                  <ul>
                    {items.map((entry, i) => {
                      const row =
                        typeof entry === 'object' && entry !== null && !Array.isArray(entry) ? entry : {};
                      return (
                        <li key={i}>
                          {typeof row.id === 'string' && typeof row.title === 'string' ? (
                            typeof row.href === 'string' ? (
                              <Link to={row.href}>{row.title}</Link>
                            ) : r.capability === 'semantic.search' ? (
                              row.title
                            ) : (
                              <Link to={routeFor('element', row.id)}>{row.title}</Link>
                            )
                          ) : (
                            Object.entries(row)
                              .map(([k, v]) => nameOf(k) + ' ' + scalar(v as Value))
                              .join(' · ')
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
                {resultId && (
                  <Link
                    to={routeFor(
                      r.capability || '',
                      resultId,
                      typeof data.object_type_id === 'string' ? data.object_type_id : undefined,
                    )}
                  >
                    {c.r7_open_result}
                  </Link>
                )}
                <details>
                  <summary>{c.r7_receipt}</summary>
                  <small>
                    {r.as_of && new Date(r.as_of).toLocaleString()} · {r.id}
                  </small>
                  <ul>
                    {r.sources?.map((s) => (
                      <li key={s.kind + s.id + (s.chunk_id || '')}>
                        {s.kind === 'entity' || s.kind === 'edition' ? (
                          <Link to={s.href || routeFor('element', s.id)}>{s.title || c.r9_basis_query}</Link>
                        ) : (
                          s.id
                        )}{' '}
                        · v{s.version}
                      </li>
                    ))}
                  </ul>
                </details>
              </>
            )}
          </section>
        );
      })}
    </section>
  );
}
