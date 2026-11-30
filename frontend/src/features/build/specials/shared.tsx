import { Button, Input, Modal, Select } from 'antd';
import { useState, type ReactNode } from 'react';
import { terms } from '../../../i18n/zh-CN';
import { useWorkspaceGuard } from '../../../app/useWorkspaceGuard';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
export const c = terms.specials;
export type Row = { id: string; title: string; kind: string; version: number; status: string };
export type Period = { subject_label: string; role: string; org_id?: string; start: string; end: string };
export type Project = Row & {
  payload: {
    scope: string;
    objective?: string;
    owner?: string;
    work_period?: string;
    original_work_status?: string;
    original_work_conclusion?: string;
    work_type?: string;
    subject_org_ids?: string[];
    role_periods?: Period[];
  };
};
export type Material = Row & {
  registration: {
    category: string;
    disposition: string;
    note?: string;
    reviewed: boolean;
    related_material_id?: string;
  };
  matter_ids: string[];
};
export type Matter = Row & {
  payload: {
    description: string;
    original_finding: string;
    original_conclusion: string;
    original_source_note: string;
    review_note: string;
    review_state: string;
  };
};
export type Ref = {
  source_id: string;
  source_type?: string;
  material_id?: string;
  anchor_id?: string;
  source_version?: string;
  chunk_id?: string;
  evidence_id?: string;
  row_no?: number;
  column_name?: string;
  sheet_name?: string;
  quote: string;
  locator?: string;
  matter_id?: string;
};
export type Evidence = Row & {
  payload: { source_ref: Ref; matter_id: string; stance: string; review_state: string; note: string };
};
export type Candidate = {
  id: string;
  kind: string;
  title: string;
  content: string;
  status: string;
  source_refs: Ref[];
  matter_ids: string[];
  mode?: string;
  review_note?: string;
  boundary?: string;
  questions?: string;
  followup_owner?: string;
  entity_id?: string;
  changeset_id?: string;
};
export type SpecialData = {
  project: Project;
  materials: Material[];
  matters: Matter[];
  evidence: Evidence[];
  candidates: Candidate[];
  outputs: Row[];
  collections: Row[];
  categories: Record<string, string>;
  dispositions: Record<string, string>;
  stances: Record<string, string>;
  jobs: {
    id: string;
    status: string;
    message: string;
    result?: {
      changeset_id?: string;
      invalid_candidates?: { title: string; reason: string }[];
      phases?: { name: string }[];
      coverage?: Record<string, { title: string; processed: number; parts: number }>;
    };
  }[];
  deliveries: { id: string; version: number; note: string; reviewer: string; created_at: string }[];
  activities: { id: number; action: string; detail: string; actor: string; created_at: string }[];
  audit: {
    ready: boolean;
    checks: {
      panel: 'materials' | 'matters' | 'review' | 'refinement' | 'task';
      message: string;
      material_title?: string;
      matter_id?: string;
      evidence_id?: string;
      task_id?: string;
    }[];
  };
};
export type Props = { data: SpecialData; reload: () => void; canEdit: boolean; canReview: boolean };
export const address = (id: string) => '/build/specials/' + encodeURIComponent(id);
export const labels = (values: Record<string, string>) =>
  Object.entries(values).map(([value, label]) => ({ value, label }));
export const choices = (rows: { id: string; title: string }[]) =>
  rows.map((row) => ({ value: row.id, label: row.title }));
export function sourceLink(ref: Ref) {
  const id = encodeURIComponent(ref.source_id || ref.material_id || '');
  if (ref.source_type === 'dataset')
    return (
      '/datasets/' +
      id +
      '?' +
      new URLSearchParams({ row: String(ref.row_no ?? ''), sheet: ref.sheet_name ?? '' })
    );
  const p = new URLSearchParams();
  if (ref.anchor_id) p.set('anchor', ref.anchor_id);
  if (ref.source_version) p.set('source_version', ref.source_version);
  return '/materials/' + id + '?' + p;
}
export const statusText = (key: string) =>
  ({
    ...terms.statuses.element,
    ...terms.statuses.recipe,
    ...(c as Record<string, string>),
    needs_more: c.needsMore,
  })[key] ?? key;
export function Field({
  name,
  value,
  onChange,
  multiline = false,
  required = false,
}: {
  name: string;
  value: string;
  onChange: (v: string) => void;
  multiline?: boolean;
  required?: boolean;
}) {
  const props = {
    value,
    required,
    onChange: (e: { target: { value: string } }) => onChange(e.target.value),
    maxLength: 12000,
  };
  return (
    <label className={styles.field}>
      {name}
      {multiline ? <Input.TextArea rows={3} {...props} /> : <Input {...props} />}
    </label>
  );
}
export function Pick({
  name,
  values,
  options,
  onChange,
  multiple = false,
  onSearch,
}: {
  name: string;
  values: string[];
  options: { value: string; label: string }[];
  onChange: (ids: string[]) => void;
  multiple?: boolean;
  onSearch?: (q: string) => void;
}) {
  return (
    <label className={styles.field}>
      {name}
      <Select
        aria-label={name}
        mode={multiple ? 'multiple' : undefined}
        showSearch={onSearch ? { filterOption: false, onSearch } : { optionFilterProp: 'label' }}
        allowClear
        options={options}
        value={multiple ? values : values[0]}
        onChange={(v) => onChange(Array.isArray(v) ? v : v ? [v] : [])}
      />
    </label>
  );
}
export function Operation({
  title,
  confirmText,
  capability,
  input,
  valid = true,
  children,
  after,
  onClose,
}: {
  title: string;
  confirmText?: string;
  capability: string;
  input: unknown;
  valid?: boolean;
  children: ReactNode;
  after: () => void;
  onClose: () => void;
}) {
  const action = useWorkAction();
  const [dirty, setDirty] = useState(false);
  useWorkspaceGuard(dirty);
  return (
    <Modal
      open
      title={title}
      onCancel={() => {
        if (!action.busy) onClose();
      }}
      okText={confirmText ?? c.save}
      cancelText={terms.actions.cancel}
      okButtonProps={{ disabled: !valid, 'aria-label': confirmText ?? c.save }}
      confirmLoading={action.busy}
      onOk={() =>
        void action.run(capability, input, () => {
          after();
          onClose();
        })
      }
    >
      <div className={styles.stack} onChange={() => setDirty(true)}>
        {children}
        {action.feedback}
      </div>
    </Modal>
  );
}
export function PageNav({
  total,
  offset,
  onChange,
  limit = 40,
}: {
  total: number;
  offset: number;
  onChange: (i: number) => void;
  limit?: number;
}) {
  return total > limit ? (
    <div>
      <Button disabled={!offset} onClick={() => onChange(Math.max(0, offset - limit))}>
        {c.prev}
      </Button>{' '}
      {offset + 1}–{Math.min(offset + limit, total)} / {total}{' '}
      <Button disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
        {c.next}
      </Button>
    </div>
  ) : null;
}
