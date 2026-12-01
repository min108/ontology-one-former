import { Alert, Button, Table } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useSessionStore } from '../../../state/session';
import { QuestionPanel } from './QuestionPanel';
import type { EffectiveEdition } from '../../../api/generated/types';
import { EditionBasis } from '../EffectiveEdition';
import { BusinessDatePicker, FoldRow } from '../../../ui';
import { useLifetime } from '../../build/shared';
import styles from '../../build/Build.module.css';
import { c, display, invoke, type ObjectRef, type Receipt, type Scalar } from './model';
import { ReceiptView } from './ObjectWorkspace';

type Result = {
  counts?: Record<string, number>;
  items: Record<string, Scalar | ObjectRef>[];
  verification_note?: string;
  unit?: string;
  edition?: EffectiveEdition;
  receipt: Receipt;
};
const names: Record<string, string> = {
  pass: c.r4_rule_outcome_pass,
  violate: c.r4_rule_outcome_violate,
  needs_review: c.r4_rule_outcome_review,
  not_applicable: c.r4_gate_not_applicable,
};
export function EvaluationPanel({ id, kind }: { id: string; kind: 'rule' | 'metric' }) {
  const life = useLifetime();
  const demo = useSessionStore((s) => Boolean(s.session?.demo));
  const [date, setDate] = useState(demo ? '2026-11-01' : ''),
    [report, setReport] = useState<Result>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  async function run() {
    if (busy) return;
    const signal = life.current?.signal;
    setBusy(true);
    setError('');
    setReport(undefined);
    try {
      const result = await invoke<Result>(
        kind + '.evaluate',
        { entity_id: id, ...(date && { as_of: date }), limit: 50 },
        signal,
      );
      if (!signal?.aborted) setReport(result);
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <>
      <section className={styles.card}>
        <FoldRow title={c.r5_try} summary={kind === 'rule' ? c.r5_run : c.r5_metric_run}>
          <div className={styles.actions}>
            <BusinessDatePicker value={date} aria-label={c.r5_business_date} onChange={setDate} />
            <Button type="primary" loading={busy} onClick={() => void run()}>
              {kind === 'rule' ? c.r5_run : c.r5_metric_run}
            </Button>
          </div>
          {error && <Alert type="error" role="alert" title={error} />}
          {report && (
            <>
              <h3>{c.r5_result}</h3>
              {report.edition && <EditionBasis basis={report.edition} link />}
              {report.counts && (
                <div className={styles.actions}>
                  {Object.entries(report.counts).map(([key, n]) => (
                    <span key={key}>
                      {names[key]} <strong>{n}</strong>
                    </span>
                  ))}
                </div>
              )}
              {report.verification_note && !!report.counts?.violate && <p>{report.verification_note}</p>}
              <Table
                size="small"
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                rowKey={(r, index) => String(index) + '-' + String(r.reason ?? r.value)}
                dataSource={report.items}
                columns={
                  kind === 'rule'
                    ? [
                        { title: c.r5_decision, render: (_, r) => names[String(r.outcome)] },
                        { title: c.r5_why, dataIndex: 'reason' },
                        {
                          title: c.r5_source_row,
                          render: (_, r) => {
                            const ref = r.object_ref as ObjectRef;
                            const params = new URLSearchParams({
                              binding: ref.binding_id,
                              keys: JSON.stringify(ref.key),
                            });
                            return (
                              <Link
                                to={'/ontology/objects/' + encodeURIComponent(ref.object_type) + '?' + params}
                              >
                                {Object.values(ref.key).map(display).join(' · ')}
                              </Link>
                            );
                          },
                        },
                      ]
                    : [
                        {
                          title: c.r5_result,
                          render: (_, r) => display(r.value as Scalar) + ' ' + (report.unit ?? ''),
                        },
                      ]
                }
              />
              <ReceiptView receipt={report.receipt} />
            </>
          )}
        </FoldRow>
      </section>
      <QuestionPanel id={id} kind={kind} />
    </>
  );
}
