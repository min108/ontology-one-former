import { Button, Checkbox, Input, InputNumber, Select } from 'antd';
import { useState } from 'react';
import s from '../build/Build.module.css';
import { c } from '../build/workbenches/shared';

export const comparisonOperations = {
  derive: c.r12_derive,
  top_n: c.r12_top_n,
  share: c.r12_share,
  rank: c.r12_rank,
  compare: c.r12_compare_periods,
  dedupe: c.r12_dedupe,
  detect: c.r12_detect,
};
type Method = keyof typeof comparisonOperations;
type Detection = 'duplicate' | 'threshold' | 'change';
export function isComparison(op: string): op is Method {
  return Object.hasOwn(comparisonOperations, op);
}

export function ComparisonControls({
  method,
  columns,
  symbols,
  run,
  busy,
  disabled,
}: {
  method: Method;
  columns: string[];
  symbols: Record<string, string>;
  run: (input: Record<string, unknown>) => void;
  busy: boolean;
  disabled: boolean;
}) {
  const [column, setColumn] = useState(columns[0] || '');
  const [groups, setGroups] = useState<string[]>([]);
  const [period, setPeriod] = useState('');
  const [base, setBase] = useState('');
  const [current, setCurrent] = useState('');
  const [name, setName] = useState('');
  const [expression, setExpression] = useState('');
  const [limit, setLimit] = useState<number | null>(10);
  const [threshold, setThreshold] = useState<number | null>(null);
  const [comparison, setComparison] = useState('gt');
  const [detection, setDetection] = useState<Detection>('duplicate');
  const [descending, setDescending] = useState(true);
  const anomaly = method === 'detect';
  const change = anomaly && detection === 'change';
  const test = anomaly && detection === 'threshold';
  const duplicate = method === 'dedupe' || (anomaly && detection === 'duplicate');
  const paired = method === 'compare' || change;
  const ordered = method === 'top_n' || method === 'rank';
  const hasColumn = !(method === 'derive' || duplicate);
  const columnOptions = columns.map((value) => ({ value, label: value }));
  const incomplete =
    (hasColumn && !column) ||
    (method === 'derive' && (!name.trim() || !expression.trim())) ||
    (paired &&
      (!period ||
        !base.trim() ||
        !current.trim() ||
        base.trim() === current.trim() ||
        groups.includes(period))) ||
    ((change || test) && (threshold === null || (change && threshold < 0))) ||
    (method === 'top_n' && !limit);
  function calculate() {
    const input: Record<string, unknown> = { op: method };
    if (hasColumn) input.column = column;
    if (method !== 'derive' && !test) input.columns = groups;
    if (ordered) input.descending = descending;
    if (method === 'top_n') input.limit = limit;
    if (method === 'derive') Object.assign(input, { name: name.trim(), expression: expression.trim() });
    if ((method === 'share' || method === 'rank') && name.trim()) input.name = name.trim();
    if (paired)
      Object.assign(input, {
        period_column: period,
        baseline: base.trim(),
        current: current.trim(),
      });
    if (anomaly) input.detection = detection;
    if (change || test) input.value = threshold;
    if (test) input.comparison = comparison;
    run(input);
  }
  return (
    <>
      {anomaly && (
        <label>
          {c.r12_exception_type}
          <Select
            className={s['filter-value']}
            showSearch={{ optionFilterProp: 'label' }}
            placeholder={c.r5_choose}
            aria-label={c.r12_exception_type}
            value={detection}
            onChange={setDetection}
            options={[
              { value: 'duplicate', label: c.r12_duplicates },
              { value: 'threshold', label: c.r12_threshold },
              { value: 'change', label: c.r12_period_change },
            ]}
          />
        </label>
      )}
      {hasColumn && (
        <label>
          {c.r9_column}
          <Select
            className={s['filter-value']}
            showSearch={{ optionFilterProp: 'label' }}
            aria-label={c.r9_column}
            value={column}
            onChange={setColumn}
            options={columnOptions}
          />
        </label>
      )}
      {method !== 'derive' && !test && (
        <label>
          {duplicate ? c.r12_identity_columns : c.r9_group}
          <Select
            className={s['filter-value']}
            showSearch={{ optionFilterProp: 'label' }}
            placeholder={c.r5_choose}
            mode="multiple"
            aria-label={duplicate ? c.r12_identity_columns : c.r9_group}
            value={groups}
            onChange={setGroups}
            options={columnOptions.filter((o) => !paired || o.value !== period)}
          />
        </label>
      )}
      {(method === 'derive' || method === 'share' || method === 'rank') && (
        <label>
          {c.r12_result_column}
          <Input
            aria-label={c.r12_result_column}
            value={name}
            maxLength={100}
            onChange={(e) => setName(e.target.value)}
            placeholder={
              method === 'share' ? c.r12_percentage : method === 'rank' ? c.r12_rank_column : undefined
            }
          />
        </label>
      )}
      {method === 'derive' && (
        <>
          <label>
            {c.r12_insert_field}
            <Select
              className={s['filter-value']}
              showSearch={{ optionFilterProp: 'label' }}
              placeholder={c.r5_choose}
              aria-label={c.r12_insert_field}
              value={undefined}
              onChange={(key: string) => setExpression((old) => old + key)}
              options={Object.entries(symbols).map(([value, label]) => ({ value, label }))}
            />
          </label>
          <label>
            {c.r12_formula}
            <Input
              value={expression}
              aria-label={c.r12_formula}
              maxLength={500}
              onChange={(e) => setExpression(e.target.value)}
            />
          </label>
        </>
      )}
      {method === 'top_n' && (
        <label>
          {c.r12_row_limit}
          <InputNumber
            aria-label={c.r12_row_limit}
            value={limit}
            min={1}
            max={10000}
            precision={0}
            onChange={setLimit}
          />
        </label>
      )}
      {ordered && (
        <Checkbox checked={descending} onChange={(e) => setDescending(e.target.checked)}>
          {c.r9_down}
        </Checkbox>
      )}
      {paired && (
        <>
          <label>
            {c.r12_period_field}
            <Select
              className={s['filter-value']}
              showSearch={{ optionFilterProp: 'label' }}
              placeholder={c.r5_choose}
              aria-label={c.r12_period_field}
              value={period || undefined}
              options={columnOptions.filter((o) => !groups.includes(o.value))}
              onChange={setPeriod}
            />
          </label>
          <label>
            {c.r12_base_period}
            <Input value={base} onChange={(e) => setBase(e.target.value)} />
          </label>
          <label>
            {c.r12_current_period}
            <Input value={current} onChange={(e) => setCurrent(e.target.value)} />
          </label>
        </>
      )}
      {test && (
        <label>
          {c.r9_condition}
          <Select
            className={s['filter-value']}
            showSearch={{ optionFilterProp: 'label' }}
            placeholder={c.r5_choose}
            aria-label={c.r9_condition}
            value={comparison}
            onChange={setComparison}
            options={[
              { value: 'gt', label: c.r9_gt },
              { value: 'gte', label: c.r9_gte },
              { value: 'lt', label: c.r9_lt },
              { value: 'lte', label: c.r9_lte },
            ]}
          />
        </label>
      )}
      {(change || test) && (
        <label>
          {change ? c.r12_change_percent : c.r12_threshold}
          <InputNumber
            aria-label={change ? c.r12_change_percent : c.r12_threshold}
            value={threshold}
            onChange={setThreshold}
            min={change ? 0 : undefined}
          />
        </label>
      )}
      <Button onClick={calculate} loading={busy} disabled={disabled || incomplete}>
        {c.r9_run}
      </Button>
    </>
  );
}
