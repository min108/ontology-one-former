import { Button, Checkbox, Input, Select } from 'antd';
import { useState } from 'react';
import type { ElementListResult, JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { useResource } from '../admin/shared';
import styles from '../build/Build.module.css';

const copy = terms.labels;
const labels: Record<string, string> = copy;
export type Shape = {
  type?: string | string[];
  enum?: string[];
  items?: Shape;
  anyOf?: Shape[];
  properties?: Record<string, Shape>;
  required?: string[];
};
const references: Record<string, string> = {
  source_type: 'object_type',
  target_type: 'object_type',
  object_type: 'object_type',
  extends: 'object_type',
  implements: 'object_type',
  reports_to: 'position',
  org_id: 'organization',
  organization_id: 'organization',
  position_id: 'position',
  party_id: 'party',
  rule_id: 'rule',
  material_id: 'material',
  data_id: 'data',
  skill_id: 'skill',
  knowledge_id: 'knowledge',
  refers_to: '',
};
export const fieldName = (key: string) =>
  labels['r4bl_field_' + key] ?? labels['r2_card_field_' + key] ?? key;
export const enumName = (v: string) => labels['r4bl_enum_' + v] ?? v;
export const objectValue = (v: JsonValue | undefined): Record<string, JsonValue> =>
  v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, JsonValue>) : {};

function Reference({
  field,
  label,
  value,
  many,
  change,
}: {
  field: string;
  label: string;
  value: JsonValue | undefined;
  many: boolean;
  change: (v: JsonValue) => void;
}) {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const params = new URLSearchParams({
    pillar: 'all',
    q: query,
    page_size: '40',
    kind: references[field] ?? '',
  });
  const result = useResource<ElementListResult>('/v2/elements?' + params, open);
  return (
    <Select
      aria-label={label}
      mode={many ? 'multiple' : undefined}
      value={
        many
          ? Array.isArray(value)
            ? value.map(String)
            : []
          : typeof value === 'string' && value
            ? value
            : undefined
      }
      placeholder={copy.r4bl_select}
      onOpenChange={setOpen}
      loading={result.refreshing}
      showSearch={{ filterOption: false, onSearch: setQuery }}
      options={result.data?.data.items.map((row) => ({ value: row.id, label: row.title })) ?? []}
      onChange={(v) => change(v)}
    />
  );
}

export function DraftField({
  field,
  schema,
  value,
  change,
  title,
}: {
  field: string;
  schema: Shape;
  value?: JsonValue;
  change: (v: JsonValue) => void;
  title?: string;
}) {
  const shape = schema.anyOf?.find((s) => s.type !== 'null') ?? schema;
  const type = Array.isArray(shape.type) ? shape.type.find((t) => t !== 'null') : shape.type;
  const label = title ?? fieldName(field);
  if (Object.hasOwn(references, field))
    return (
      <div className={styles.field}>
        <span>{label}</span>
        <Reference field={field} label={label} value={value} many={type === 'array'} change={change} />
      </div>
    );
  if (shape.enum)
    return (
      <div className={styles.field}>
        <span>{label}</span>
        <Select
          aria-label={label}
          value={typeof value === 'string' && value ? value : undefined}
          placeholder={copy.r4bl_select}
          onChange={change}
          options={shape.enum.map((v) => ({ value: v, label: enumName(v) }))}
        />
      </div>
    );
  if (type === 'boolean')
    return (
      <Checkbox checked={value === true} onChange={(e) => change(e.target.checked)}>
        {label}
      </Checkbox>
    );
  if (type === 'object') {
    const record = objectValue(value);
    return (
      <fieldset className={styles.stack}>
        <legend>{label}</legend>
        {Object.entries(shape.properties ?? {})
          .filter(([key]) => key !== 'source_refs')
          .map(([key, s]) => (
            <DraftField
              key={key}
              field={key}
              schema={s}
              value={record[key]}
              change={(v) => change({ ...record, [key]: v })}
            />
          ))}
      </fieldset>
    );
  }
  if (type === 'array') {
    const rows = Array.isArray(value) ? value : [],
      item = shape.items ?? { type: 'string' };
    if (item.type === 'string' || item.enum)
      return (
        <div className={styles.field}>
          <span>{label}</span>
          <Select
            aria-label={label}
            mode={item.enum ? 'multiple' : 'tags'}
            value={rows.map(String)}
            onChange={change}
            tokenSeparators={['，', ',', '；']}
            options={item.enum?.map((v) => ({ value: v, label: enumName(v) }))}
          />
        </div>
      );
    function add() {
      const newRow: Record<string, JsonValue> = {};
      if (item.properties?.key) {
        const occupied = new Set(rows.map((r) => objectValue(r).key));
        let number = rows.length + 1;
        while (occupied.has(field + '_' + number)) number++;
        newRow.key = field + '_' + number;
      }
      if (field === 'article_sections') newRow.id = crypto.randomUUID();
      change([...rows, newRow]);
    }
    return (
      <fieldset className={styles.stack}>
        <legend>{label}</legend>
        {rows.map((row, i) => (
          <div
            key={typeof objectValue(row).id === 'string' ? String(objectValue(row).id) : i}
            className={styles.stack}
          >
            <DraftField
              field={field}
              title={label + ' ' + (i + 1)}
              schema={item}
              value={row}
              change={(v) => change(rows.map((old, n) => (n === i ? v : old)))}
            />
            <Button onClick={() => change(rows.filter((_, n) => n !== i))}>{copy.r4bl_delete_row}</Button>
          </div>
        ))}
        <Button onClick={add}>
          {copy.r4bl_add_row} · {label}
        </Button>
      </fieldset>
    );
  }
  return (
    <label className={styles.field}>
      {label}
      <Input.TextArea
        aria-label={label}
        value={typeof value === 'string' ? value : ''}
        autoSize={{ minRows: 1, maxRows: 8 }}
        maxLength={64000}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );
}
