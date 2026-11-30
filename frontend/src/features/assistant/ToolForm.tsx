import { Input, Select, Switch } from 'antd';
import { terms } from '../../i18n/zh-CN';
import { nameOf, type Schema, type Tool, type Value } from './model';
import styles from './Workspace.module.css';
const c = terms.labels;
function shape(field: Schema) {
  return field.anyOf?.find((s) => s.type !== 'null') || field;
}
export function argumentsFor(tool: Tool | undefined, values: Record<string, string>) {
  const args: Record<string, Value> = {};
  if (!tool) return args;
  for (const [key, raw] of Object.entries(values)) {
    if (!raw.trim() || !(key in tool.schema.properties)) continue;
    const type = shape(tool.schema.properties[key]).type;
    if (type === 'integer' || type === 'number') {
      const num = Number(raw);
      if (!Number.isFinite(num)) throw Error(c.r7_check_fields);
      args[key] = num;
    } else if (type === 'boolean') args[key] = raw === 'true';
    else if (type === 'array' || type === 'object') {
      try {
        args[key] = JSON.parse(raw) as Value;
      } catch {
        throw Error(c.r7_check_fields);
      }
    } else args[key] = raw.trim();
  }
  if (tool.schema.required?.some((k) => !(k in args))) throw Error(c.r7_check_fields);
  return args;
}
export function ToolForm({
  tool,
  values,
  change,
}: {
  tool: Tool;
  values: Record<string, string>;
  change: (v: Record<string, string>) => void;
}) {
  const fields = Object.entries(tool.schema.properties).filter(
    ([key]) => !['tenant_id', 'offset'].includes(key),
  );
  const inputs = (entries: typeof fields) =>
    entries.map(([key, field]) => {
      const def = shape(field),
        value = values[key] || '';
      const props = {
        'aria-label': nameOf(key),
        value,
        onChange: (s: string) => change({ ...values, [key]: s }),
      };
      return (
        <label className={styles.field} key={key}>
          <span>
            {nameOf(key)}
            {tool.schema.required?.includes(key) ? ' *' : ''}
          </span>
          {def.enum ? (
            <Select
              {...props}
              value={value || undefined}
              allowClear
              options={def.enum.map((e) => ({ label: e, value: e }))}
              onChange={(s) => props.onChange(s || '')}
            />
          ) : def.type === 'boolean' ? (
            <Switch
              aria-label={props['aria-label']}
              checked={value === 'true'}
              onChange={(b) => props.onChange(String(b))}
            />
          ) : def.type === 'array' || def.type === 'object' ? (
            <Input.TextArea
              {...props}
              rows={2}
              placeholder={def.type === 'array' ? '[]' : '{}'}
              onChange={(e) => props.onChange(e.target.value)}
            />
          ) : (
            <Input
              {...props}
              type={def.type === 'integer' || def.type === 'number' ? 'number' : 'text'}
              onChange={(e) => props.onChange(e.target.value)}
            />
          )}
        </label>
      );
    });
  const initial = fields.filter(
    ([key]) =>
      tool.schema.required?.includes(key) ||
      ['q', 'entity_id', 'material_id', 'object_type', 'text'].includes(key),
  );
  const other = fields.filter((e) => !initial.includes(e));
  return (
    <div className={styles.fields}>
      {inputs(initial)}
      {other.length > 0 && (
        <details>
          <summary>{c.r7_options}</summary>
          <div className={styles.fields}>{inputs(other)}</div>
        </details>
      )}
    </div>
  );
}
