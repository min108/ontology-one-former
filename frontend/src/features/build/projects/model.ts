import { useSearchParams } from 'react-router-dom';
import { terms } from '../../../i18n/zh-CN';
import { useResource } from '../../admin/shared';

export const c = terms.workProjects;
export type WorkRecord = {
  id: string;
  kind: string;
  title: string;
  summary: string;
  domain: string;
  source_kind: string;
  status: string;
  version: number;
  payload: {
    project_id?: string;
    objective?: string;
    scope?: string;
    expected_outputs?: string | string[];
    archive_note?: string;
    review_note?: string;
    reviewer?: string;
    reviewed_at?: string;
    submitted_at?: string;
    delivery_snapshot?: WorkSnapshot[];
    source_snapshot?: WorkSnapshot;
    target_snapshot?: WorkSnapshot;
    case_source_ref?: { material_id: string; title: string; quote?: string; chunk_id?: string };
    change_reason?: string;
    scope_note?: string;
    review_boundary?: string;
    project_mode?: string;
    topic_label?: string;
    owner?: string;
    owner_user_id?: string;
    work_period?: string;
    period?: string;
    due_date?: string;
    original_work_status?: string;
    delivery_version?: number;
    organizing_summary?: {
      material_count: number;
      matter_count: number;
      matters_checked: number;
      candidates: number;
    };
    task_type?: string;
    priority?: string;
    priority_label?: string;
    workbench_order?: number;
    business_theme?: string;
    business_activity?: string;
    brief_revision?: number;
    task_brief?: string;
    instruction?: string;
    checklist?: (string | { item: string; done?: boolean; required?: boolean })[];
    delivery_requirements?: string;
    reference_knowledge_id?: string;
    return_note?: string;
    delivery_note?: string;
  };
};
export type Catalog = {
  tasks: WorkRecord[];
  projects: WorkRecord[];
  types: { value: string; label: string }[];
};
export const isDone = (item: Pick<WorkRecord, 'status'>) =>
  ['completed', 'published', 'archived'].includes(item.status);
export function statusLabel(key: string) {
  return c.statusNames[key as keyof typeof c.statusNames] ?? key;
}
export function sourceLabel(key: string) {
  return c.sourceNames[key as keyof typeof c.sourceNames] ?? key;
}
export function taskDisplayTitle(
  task: Pick<WorkRecord, 'title' | 'payload'>,
  project?: Pick<WorkRecord, 'title'>,
) {
  return project && !task.payload.brief_revision && c.genericTaskTitles.includes(task.title)
    ? project.title + '：' + task.title
    : task.title;
}
export function useCatalog() {
  return useResource<Catalog>('/work/catalog');
}
export function useCatalogFilters() {
  const [params, setParams] = useSearchParams();
  function change(key: string, value: string) {
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  }
  return { params, change };
}

export type WorkSnapshot = {
  id: string;
  title: string;
  kind: string;
  version: number;
  role?: string;
  summary?: string;
  status?: string;
};
export type WorkRole = keyof typeof c.objectRoles;
export type WorkObject = {
  id: string;
  target: string;
  title: string;
  kind: string;
  summary: string;
  role: WorkRole;
  entity_version: number;
  entity_status: string;
  done: boolean;
  required: boolean;
  meta: { managed_by?: string; note?: string; locator?: string; historical_reference?: boolean };
  task_id?: string;
  task_title?: string;
};
export type TaskType = {
  value: string;
  label: string;
  description: string;
  output_kinds: string[];
  checks: string[];
};
export type WorkDossier = {
  scenario_id?: string;
  task_assignees?: { id: string; label: string }[];
  entity: WorkRecord;
  project?: WorkRecord | null;
  tasks?: WorkRecord[];
  types: TaskType[];
  type?: TaskType | null;
  objects: WorkObject[];
  task_objects?: WorkObject[];
  activities: { id: number; action: string; detail: string; actor: string; created_at: string }[];
  can_edit: boolean;
  can_review?: boolean;
  missing?: string[];
  legacy?: boolean;
  progress?: number;
};
export type Suggestion = { task_type: string; title: string; instruction: string; rationale?: string };
export function workHref(kind: string, id: string) {
  const path =
    (
      { material: '/materials/', dataset: '/datasets/', project: '/projects/', task: '/tasks/' } as Record<
        string,
        string
      >
    )[kind] ?? '/assets/';
  return path + encodeURIComponent(id);
}
export const revision = (row: WorkRecord) => ({ entity_id: row.id, version: row.version });
export const kindLabel = (kind: string) => terms.kinds[kind as keyof typeof terms.kinds] ?? kind;
export const outputLines = (value?: string | string[]) =>
  Array.isArray(value)
    ? value
    : (value
        ?.split(/[；;\n]/)
        .map((v) => v.trim())
        .filter(Boolean) ?? []);
