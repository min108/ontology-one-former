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
    project_mode?: string;
    topic_label?: string;
    owner?: string;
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
    checklist?: (string | { item: string; done?: boolean })[];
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
