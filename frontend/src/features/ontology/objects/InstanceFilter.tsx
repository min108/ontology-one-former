import { useState } from 'react';
import { Button, Input, Select } from 'antd';
import styles from '../../build/Build.module.css';
import { c, type ObjectSchema } from './model';

export type InstanceCondition = { property: string; op: string; value?: string | string[] };

export function InstanceFilter({
  schema,
  apply,
}: {
  schema: ObjectSchema;
  apply: (conditions: InstanceCondition[]) => void;
}) {
  const [field, setField] = useState(''),
    [op, setOp] = useState('eq'),
    [low, setLow] = useState(''),
    [high, setHigh] = useState('');
  const datatype = schema.properties.find((p) => p.key === field)?.datatype;
  const ordered = ['integer', 'decimal', 'date'].includes(datatype || '');
  const range = op === 'between';
  const unary = op === 'is_null' || op === 'is_not_null';
  const options = [
    { value: 'eq', label: c.r5_eq },
    { value: 'gt', label: c.r5_gt },
    { value: 'gte', label: c.r9_gte },
    { value: 'lt', label: c.r5_lt },
    { value: 'lte', label: c.r9_lte },
    ...(ordered ? [{ value: 'between', label: c.r12_inclusive_bounds }] : []),
    ...(!datatype || ['string', 'enum'].includes(datatype)
      ? [{ value: 'contains', label: c.r5_contains }]
      : []),
    { value: 'is_null', label: c.r12_empty_value },
    { value: 'is_not_null', label: c.r12_present_value },
  ];
  function submit() {
    if (!field || (!unary && !range && !low.trim())) apply([]);
    else if (unary) apply([{ property: field, op }]);
    else apply([{ property: field, op, value: range ? [low, high] : low }]);
  }
  return (
    <>
      <Select
        aria-label={c.r5_filter_property}
        placeholder={c.r5_filter_property}
        allowClear
        value={field || undefined}
        options={schema.properties.map((p) => ({ value: p.key, label: p.name }))}
        onChange={(key) => {
          setField(key ?? '');
          setOp('eq');
          setLow('');
          setHigh('');
        }}
      />
      <Select aria-label={c.r5_filter_op} value={op} options={options} onChange={setOp} />
      {!unary && (
        <Input
          className={styles['filter-value']}
          prefix={range ? <span aria-hidden="true">{c.r12_range_low}</span> : undefined}
          aria-label={range ? c.r12_range_low : c.r5_filter_value}
          placeholder={range ? c.r12_range_low : c.r5_enter_text}
          type={datatype === 'date' ? 'date' : 'text'}
          value={low}
          onChange={(event) => setLow(event.target.value)}
        />
      )}
      {range && (
        <Input
          className={styles['filter-value']}
          prefix={<span aria-hidden="true">{c.r12_range_high}</span>}
          aria-label={c.r12_range_high}
          placeholder={c.r12_range_high}
          type={datatype === 'date' ? 'date' : 'text'}
          value={high}
          onChange={(event) => setHigh(event.target.value)}
        />
      )}
      <Button disabled={range && (!low.trim() || !high.trim())} onClick={submit}>
        {c.r5_filters}
      </Button>
    </>
  );
}
