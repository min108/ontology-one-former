import { Table } from 'antd';
import { terms } from '../../i18n/zh-CN';

const c = terms.labels;
type Result = {
  questions: number;
  answered: number;
  correct_pct: number | null;
  numeric_pct: number | null;
  basis_pct: number | null;
  unverified_pct: number | null;
  fabrication_pct: number | null;
  median_seconds: number | null;
  median_user_actions: number | null;
};
export type Effect = {
  model: string;
  pack: string;
  finished_at: string;
  review?: { role: 'implementation' | 'independent' };
  A: { median_steps: number; estimated_median_minutes: number };
  B: Result;
  C: Result;
};
export function EffectComparison({ result }: { result: Effect }) {
  const pct = (value: number | null) => (value === null ? '—' : value.toFixed(1) + '%');
  const rows = [
    { name: c.r12_effect_accuracy, raw: pct(result.B.correct_pct), product: pct(result.C.correct_pct) },
    { name: c.r12_effect_numbers, raw: pct(result.B.numeric_pct), product: pct(result.C.numeric_pct) },
    { name: c.r12_effect_basis, raw: pct(result.B.basis_pct), product: pct(result.C.basis_pct) },
    {
      name: c.r12_effect_uncertain,
      raw: pct(result.B.unverified_pct),
      product: pct(result.C.unverified_pct),
    },
    {
      name: c.r12_effect_invented,
      raw: result.B.fabrication_pct === null ? c.r12_effect_pending : pct(result.B.fabrication_pct),
      product: result.C.fabrication_pct === null ? c.r12_effect_pending : pct(result.C.fabrication_pct),
    },
    {
      name: c.r12_effect_completed,
      raw: result.B.answered + ' / ' + result.B.questions,
      product: result.C.answered + ' / ' + result.C.questions,
    },
    {
      name: c.r12_effect_elapsed,
      raw: result.B.median_seconds ?? '—',
      product: result.C.median_seconds ?? '—',
    },
    {
      name: terms.effectReview.actions,
      raw: result.B.median_user_actions ?? '—',
      product: result.C.median_user_actions ?? '—',
    },
  ];
  return (
    <section aria-label={c.r12_effect_title}>
      <h3>{c.r12_effect_title}</h3>
      <p>
        {result.finished_at.slice(0, 10)} · {result.model} · {c.r12_effect_pack} {result.pack}
      </p>
      <Table
        size="small"
        rowKey="name"
        pagination={false}
        dataSource={rows}
        columns={[
          { title: c.r12_effect_measure, dataIndex: 'name' },
          { title: c.r12_effect_raw, dataIndex: 'raw' },
          { title: c.r12_effect_product, dataIndex: 'product' },
        ]}
      />
      <p>
        {c.r12_effect_manual} · {result.A.median_steps} {c.r12_effect_steps} ·{' '}
        {result.A.estimated_median_minutes} {c.r12_effect_minutes}
      </p>
      <p>{c.r12_effect_notice}</p>
      {result.review && (
        <p>
          {result.review.role === 'independent'
            ? terms.effectReview.independent
            : terms.effectReview.implementation}
        </p>
      )}
    </section>
  );
}
