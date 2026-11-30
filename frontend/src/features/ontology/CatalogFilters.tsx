import { Button, Checkbox, Radio, Select } from 'antd';
import { terms } from '../../i18n/zh-CN';
import type { ReactNode } from 'react';
import { FoldRow } from '../../ui';
import styles from '../build/Build.module.css';

const copy = terms.labels;
export const pillars = {
  asset: copy.r4bl_asset,
  identity: copy.r4bl_identity,
  source: copy.r4bl_source,
  event: copy.r4bl_event,
  aux: copy.r4bl_aux,
};
export const pillarKinds = {
  asset: ['data', 'rule', 'skill', 'knowledge', 'term', 'object_type', 'link_type', 'metric', 'process'],
  identity: ['organization', 'position', 'person', 'party'],
  source: ['material', 'dataset'],
  event: ['project', 'task', 'matter', 'evidence', 'issue', 'case', 'analysis'],
  aux: ['collection'],
} as const;
export type Pillar = keyof typeof pillars;
const label = {
  status: copy.r4bl_status,
  source_kind: copy.r4bl_source_kind,
  asset_source: copy.r4bl_asset_source,
  ownership: copy.r4bl_ownership,
  rule_type: copy.r4bl_rule_type,
  skill_type: copy.r4bl_skill_type,
  sensitivity: copy.r4bl_sensitivity,
  domain: copy.r4bl_domain,
  category: copy.r4bl_category,
  subcategory: copy.r4bl_subcategory,
  authority: copy.r4bl_authority,
  basis: copy.r4bl_basis,
};
type Field = keyof typeof label;
const valueLabels: Record<string, string> = {
  public: copy.r4bl_public,
  internal: copy.r4bl_internal,
  sensitive: copy.r4bl_sensitive,
  restricted: copy.r4bl_restricted,
  user: copy.r4bl_user,
  imported: copy.r4bl_imported,
  demo: copy.r4bl_demo,
  regulation: copy.r4bl_regulation,
  __empty__: copy.r4bl_unassigned,
};
type Props = {
  children?: ReactNode;
  params: URLSearchParams;
  facets: Record<string, Record<string, number>>;
  change: (values: Record<string, string>) => void;
  canReadDrafts: boolean;
};
export function CatalogFilters({ params, facets, change, canReadDrafts, children }: Props) {
  const kind = params.get('kind'),
    basis = kind === 'rule' && params.get('tree') === 'source';
  const axes: Field[] = basis ? ['authority', 'basis'] : ['domain', 'category', 'subcategory'];
  const labels = (field: Field, value: string) =>
    field === 'status'
      ? ((terms.statuses.element as Record<string, string>)[value] ?? value)
      : (valueLabels[value] ?? value);
  function select(field: Field) {
    const value = params.get(field) ?? '';
    const options = [
      { value: '', label: copy.r4bl_all },
      ...Object.entries(facets[field] ?? {}).map(([key, count]) => ({
        value: key,
        label: labels(field, key) + ' (' + count + ')',
      })),
    ];
    if (value && !options.some((o) => o.value === value))
      options.push({ value, label: labels(field, value) });
    return (
      <label className={styles.field} key={field}>
        {label[field]}
        <Select
          aria-label={label[field]}
          value={value}
          options={options}
          showSearch={{ optionFilterProp: 'label' }}
          onChange={(v) => {
            const next: Record<string, string> = { [field]: v };
            const level = axes.indexOf(field);
            if (level >= 0) for (const child of axes.slice(level + 1)) next[child] = '';
            change(next);
          }}
        />
      </label>
    );
  }
  return (
    <FoldRow
      title={copy.r4bl_filters}
      summary={
        Object.keys(label)
          .filter((key) => params.get(key))
          .map((key) => labels(key as Field, params.get(key)!))
          .join(' · ') || copy.r4bl_classify
      }
    >
      {kind === 'rule' && (
        <Radio.Group
          aria-label={copy.r4bl_classify}
          value={basis ? 'source' : 'business'}
          onChange={(e) =>
            change({
              tree: String(e.target.value),
              domain: '',
              category: '',
              subcategory: '',
              authority: '',
              basis: '',
            })
          }
          options={[
            { value: 'business', label: copy.r4bl_by_business },
            { value: 'source', label: copy.r4bl_by_basis },
          ]}
        />
      )}
      <div className={styles.toolbar}>
        {axes.filter((_, index) => index === 0 || params.get(axes[index - 1])).map(select)}
      </div>
      <div className={styles.toolbar}>
        {(
          [
            'status',
            'source_kind',
            'asset_source',
            'ownership',
            'sensitivity',
            ...(kind === 'rule' ? ['rule_type'] : kind === 'skill' ? ['skill_type'] : []),
          ] as Field[]
        ).map(select)}
      </div>
      {canReadDrafts && (
        <Checkbox
          checked={params.get('history') === 'all'}
          onChange={(e) => change({ history: e.target.checked ? 'all' : '' })}
        >
          {copy.r4bl_history}
        </Checkbox>
      )}
      {[...Object.keys(label), 'tree', 'history'].some((key) => params.has(key)) && (
        <Button
          type="link"
          onClick={() =>
            change(Object.fromEntries([...Object.keys(label), 'history', 'tree'].map((key) => [key, ''])))
          }
        >
          {copy.r3_main_catalog_clear}
        </Button>
      )}
      {children}
    </FoldRow>
  );
}
