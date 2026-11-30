import { terms } from '../../../i18n/zh-CN';
export const c = terms.materialLibrary;
export interface MaterialRow {
  id: string;
  title: string;
  summary: string;
  org_id: string;
  domain: string;
  status: string;
  source_kind: string;
  updated_at: string;
  payload: { chunk_count: number; candidate_count: number; format: string; segmentation_status: string };
}
export interface LibraryResult {
  items: MaterialRow[];
  total: number;
  facets: Record<string, Record<string, number>>;
}
export type Organization = { id: string; title: string };
export type IntakeContext = { project_id: string; task_id: string; matter_id: string };
export const sources: Record<string, string> = c.sources;
export const statuses: Record<string, string> = c.statuses;
export function parentLink({ project_id: project, task_id: task, matter_id: matter }: IntakeContext) {
  if (matter)
    return {
      label: c.backMatter,
      href: project
        ? '/projects/' + encodeURIComponent(project) + '?' + new URLSearchParams({ panel: 'matters', matter })
        : '/assets/' + encodeURIComponent(matter),
    };
  if (task) return { label: c.backTask, href: '/tasks/' + encodeURIComponent(task) };
  if (project) return { label: c.backProject, href: '/projects/' + encodeURIComponent(project) };
}
