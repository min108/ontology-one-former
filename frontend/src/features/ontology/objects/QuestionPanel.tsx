import { Alert, Button, Checkbox, Input, Select } from 'antd';
import { useState } from 'react';
import { useSessionStore } from '../../../state/session';
import { BusinessDatePicker, FoldRow } from '../../../ui';
import { useLifetime } from '../../build/shared';
import styles from '../../build/Build.module.css';
import { ResourceState } from '../../admin/shared';
import { c, display, invoke, useRead } from './model';

type Question = {
  module_id: string;
  id: string;
  question: string;
  as_of: string;
  expected: string;
  last_result: string | null;
  outcome: string;
  blocking: boolean;
  updated_at: string;
};
type Run = {
  actual: string | number | null;
  expected: string;
  receipt_id: string;
  result: 'pass' | 'fail' | 'unknown';
};
const states: Record<string, string> = { pass: c.r5_cq_pass, fail: c.r5_cq_fail, unknown: c.r5_partial };
export function QuestionPanel({ id, kind }: { id: string; kind: 'rule' | 'metric' | 'object_type' }) {
  const session = useSessionStore((s) => s.session);
  const canEdit = session?.permissions.can_edit && !session.workspace.readonly;
  const data = useRead<{ items: Question[] }>('cq.list', { entity_id: id });
  const lifetime = useLifetime();
  const [question, setQuestion] = useState(''),
    [expected, setExpected] = useState(''),
    [outcome, setOutcome] = useState('violate');
  const [day, setDay] = useState(session?.demo ? '2026-11-01' : ''),
    [blocking, setBlocking] = useState(false),
    [busy, setBusy] = useState(''),
    [error, setError] = useState('');
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [regression, setRegression] = useState('');
  async function regress(moduleId: string) {
    const signal = lifetime.current?.signal;
    setBusy(moduleId);
    setError('');
    setRegression('');
    try {
      const r = await invoke<{ passed: number; total: number; changed: number }>(
        'cq.regress',
        { module_id: moduleId },
        signal,
      );
      if (!signal?.aborted) {
        setRegression(
          c.r11_regressed
            .replace('{passed}', String(r.passed))
            .replace('{total}', String(r.total))
            .replace('{changed}', String(r.changed)),
        );
        await data.refetch();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy('');
    }
  }
  async function execute(item?: Question) {
    if (busy) return;
    const signal = lifetime.current?.signal;
    setBusy(item?.id ?? 'save');
    setError('');
    try {
      if (item) {
        const run = await invoke<Run>('cq.run', { question_id: item.id }, signal);
        if (!signal?.aborted) setRuns((prev) => ({ ...prev, [item.id]: run }));
      } else {
        await invoke('cq.save', { entity_id: id, question, expected, as_of: day, outcome, blocking }, signal);
        if (!signal?.aborted) {
          setQuestion('');
          setExpected('');
        }
      }
      if (!signal?.aborted) await data.refetch();
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy('');
    }
  }
  return (
    <section className={styles.card}>
      <FoldRow title={c.r5_cq_title} summary={c.r5_cq_hint}>
        {error && <Alert type="error" title={error} />}
        {data.error || !data.data ? (
          <ResourceState error={data.error?.message} reload={() => void data.refetch()} />
        ) : (
          <>
            {data.data.items.length === 0 && <p>{c.r5_cq_empty}</p>}
            {Array.from(new Set(data.data.items.map((q) => q.module_id))).map((m) => (
              <Button key={m} loading={busy === m} disabled={Boolean(busy)} onClick={() => void regress(m)}>
                {c.r11_rerun}
              </Button>
            ))}
            {regression && <p role="status">{regression}</p>}
            {data.data.items.map((item) => (
              <article key={item.id} className={styles.card}>
                <h3>{item.question}</h3>
                <p>
                  {c.r5_business_date} {item.as_of} · {c.r5_cq_expected} {item.expected}
                  {item.blocking ? ' · ' + c.r5_cq_block : ''}
                </p>
                <Button
                  disabled={Boolean(busy)}
                  loading={busy === item.id}
                  onClick={() => void execute(item)}
                >
                  {c.r5_cq_run}
                </Button>
                {item.last_result && <span role="status"> {states[item.last_result] ?? c.r5_partial}</span>}
                {runs[item.id] && (
                  <p>
                    {c.r5_cq_actual} {display(runs[item.id].actual)} · {runs[item.id].receipt_id}
                  </p>
                )}
              </article>
            ))}
          </>
        )}
        {canEdit && (
          <details>
            <summary>{c.r5_cq_add}</summary>
            <div className={styles.stack}>
              <label>
                {c.r5_cq_question}
                <Input value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={500} />
              </label>
              <div className={styles.actions}>
                <BusinessDatePicker aria-label={c.r5_business_date} value={day} onChange={setDay} />
                {kind === 'rule' && (
                  <Select
                    aria-label={c.r5_cq_outcome}
                    value={outcome}
                    onChange={setOutcome}
                    options={[
                      { value: 'violate', label: c.r4_rule_outcome_violate },
                      { value: 'pass', label: c.r4_rule_outcome_pass },
                      { value: 'needs_review', label: c.r4_rule_outcome_review },
                      { value: 'not_applicable', label: c.r4_gate_not_applicable },
                    ]}
                  />
                )}
                <label>
                  {c.r5_cq_expected}{' '}
                  <Input value={expected} onChange={(e) => setExpected(e.target.value)} inputMode="decimal" />
                </label>
                <Checkbox checked={blocking} onChange={(e) => setBlocking(e.target.checked)}>
                  {c.r5_cq_block}
                </Checkbox>
                <Button
                  disabled={Boolean(busy) || !day || question.trim().length < 2 || !expected.trim()}
                  loading={busy === 'save'}
                  onClick={() => void execute()}
                >
                  {c.r4bl_save}
                </Button>
              </div>
            </div>
          </details>
        )}
      </FoldRow>
    </section>
  );
}
