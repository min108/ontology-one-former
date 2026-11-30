import { Alert, Button, Checkbox, Input, Select } from 'antd';
import { useState } from 'react';
import type { JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { FoldRow } from '../../ui';
import styles from '../build/Build.module.css';
import { objectValue } from './DraftField';
import { prepareRuleValue } from './ruleEditorValues';

const copy = terms.labels;
const verdicts = {
  pass: copy.r4_rule_outcome_pass,
  violate: copy.r4_rule_outcome_violate,
  not_applicable: copy.r4_gate_not_applicable,
  needs_review: copy.r4_rule_outcome_review,
};
type RecordValue = Record<string, JsonValue>;
const text = (value: unknown) => (typeof value === 'string' ? value : '');
function expression(label: string, value: RecordValue, change: (v: RecordValue) => void) {
  return (
    <fieldset className={styles.stack}>
      <legend>{label}</legend>
      <label className={styles.field}>
        {copy.r4_rule_expression}
        <Input
          aria-label={label + ' · ' + copy.r4_rule_expression}
          value={text(value.oxl)}
          onChange={(e) => change({ ...value, oxl: e.target.value, sentence: '' })}
        />
      </label>
      <label className={styles.field}>
        {copy.r4bl_business_sentence}
        <Input
          aria-label={label + ' · ' + copy.r4bl_business_sentence}
          value={text(value.sentence)}
          onChange={(e) => change({ ...value, sentence: e.target.value })}
        />
      </label>
    </fieldset>
  );
}
function caseDraft(value: unknown) {
  const record = objectValue(value);
  return { id: crypto.randomUUID(), record, input: JSON.stringify(record.input ?? {}, null, 2) };
}

export function RuleDraftFields({
  original,
  confirmed,
  onConfirm,
  onChange,
}: {
  original: JsonValue;
  confirmed: boolean;
  onConfirm: (value: boolean) => void;
  onChange: (v: RecordValue, valid: boolean) => void;
}) {
  const initial = objectValue(original);
  const [value, setValue] = useState(initial);
  const [cases, setCases] = useState(() =>
    Array.isArray(initial.test_cases) ? initial.test_cases.map(caseDraft) : [],
  );
  const [exceptions, setExceptions] = useState(() =>
    Array.isArray(initial.exceptions)
      ? initial.exceptions.map((r) => ({ id: crypto.randomUUID(), record: objectValue(r) }))
      : [],
  );
  const [invalid, setInvalid] = useState(false);
  function edit(next: RecordValue, nextCases = cases, nextExceptions = exceptions) {
    setValue(next);
    setCases(nextCases);
    setExceptions(nextExceptions);
    onConfirm(false);
    let valid = true;
    const tests = nextCases.map((row) => {
      try {
        const parsed: unknown = JSON.parse(row.input);
        if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error();
        return { ...row.record, input: parsed };
      } catch {
        valid = false;
        return row.record;
      }
    });
    setInvalid(!valid);
    const result = { ...next, test_cases: tests, exceptions: nextExceptions.map((e) => e.record) };
    onChange(objectValue(prepareRuleValue(result, original)), valid);
  }
  return (
    <FoldRow title={copy.r4bl_judgement} summary={copy.r4_rule_expression}>
      <div className={styles.stack}>
        {(['condition', 'requirement'] as const).map((k) => (
          <div key={k}>
            {expression(
              k === 'condition' ? copy.r4bl_condition_expr : copy.r4bl_requirement_expr,
              objectValue(value[k]),
              (v) => edit({ ...value, [k]: v }),
            )}
          </div>
        ))}
        {exceptions.map((row, i) => (
          <div key={row.id}>
            {expression(copy.r4bl_exception_expr + ' ' + (i + 1), row.record, (v) =>
              edit(
                value,
                cases,
                exceptions.map((r) => (r.id === row.id ? { ...r, record: v } : r)),
              ),
            )}
            <Button
              onClick={() =>
                edit(
                  value,
                  cases,
                  exceptions.filter((r) => r.id !== row.id),
                )
              }
            >
              {copy.r4bl_delete_row}
            </Button>
          </div>
        ))}
        <Button
          onClick={() =>
            edit(value, cases, [...exceptions, { id: crypto.randomUUID(), record: { oxl: '' } }])
          }
        >
          {copy.r4bl_add_row} · {copy.r4bl_exception_expr}
        </Button>
        <Checkbox checked={confirmed} onChange={(e) => onConfirm(e.target.checked)}>
          {copy.r4_rule_sentence_confirm}
        </Checkbox>
        <h3>{copy.r4_rule_cases}</h3>
        {invalid && <Alert type="error" role="alert" title={copy.r4bl_invalid_input} />}
        {cases.map((row, i) => {
          const update = (record: RecordValue, input = row.input) =>
            edit(
              value,
              cases.map((r) => (r.id === row.id ? { ...r, input, record } : r)),
            );
          return (
            <fieldset key={row.id} className={styles.stack}>
              <legend>
                {copy.r4_rule_cases} {i + 1}
              </legend>
              <label className={styles.field}>
                {copy.r4bl_field_name}
                <Input
                  value={text(row.record.name)}
                  onChange={(e) => update({ ...row.record, name: e.target.value })}
                />
              </label>
              <label className={styles.field}>
                {copy.r4bl_test_data}
                <Input.TextArea
                  value={row.input}
                  onChange={(e) => update(row.record, e.target.value)}
                  placeholder={copy.r4bl_rule_input_hint}
                />
              </label>
              <div className={styles.field}>
                {copy.r4bl_field_expected}
                <Select
                  aria-label={copy.r4bl_field_expected}
                  value={text(row.record.expected)}
                  options={Object.entries(verdicts).map(([v, label]) => ({ value: v, label }))}
                  onChange={(v) => update({ ...row.record, expected: v })}
                />
              </div>
              <Button
                onClick={() =>
                  edit(
                    value,
                    cases.filter((r) => r.id !== row.id),
                  )
                }
              >
                {copy.r4bl_delete_row}
              </Button>
            </fieldset>
          );
        })}
        <Button onClick={() => edit(value, [...cases, caseDraft({ name: '', input: {}, expected: 'pass' })])}>
          {copy.r4bl_add_row} · {copy.r4_rule_cases}
        </Button>
      </div>
    </FoldRow>
  );
}
