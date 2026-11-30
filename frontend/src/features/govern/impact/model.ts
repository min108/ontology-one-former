import { terms } from '../../../i18n/zh-CN';

export const copy = terms.impactWork;
export type ImpactSource = {
  id: string;
  kind: string;
  title: string;
  summary: string;
  status: string;
  version: number;
};
export type ImpactEdge = {
  id: string;
  from_id: string;
  from_title: string;
  from_kind: string;
  to_id: string;
  to_title: string;
  to_kind: string;
  label: string;
  status: string;
  basis: string;
};
export type ImpactTarget = ImpactSource & {
  level: number;
  relation_status: string;
  paths: ImpactEdge[][];
  path_count: number;
  review_hint: string;
};
export type ImpactScope = {
  source: ImpactSource;
  last_change?: { version: number; reason: string; created_at: string };
  items: ImpactTarget[];
  total: number;
  identified_total: number;
  counts: { direct: number; indirect: number; candidate: number };
  coverage: {
    truncated: boolean;
    exploration_limit: number;
    path_scan_limit_per_level: number;
    scanned_paths: number;
    note: string;
  };
  disclaimer: string;
};
export type ImpactHistory = ImpactSource & {
  payload: {
    source_version: number;
    target_version: number;
    change_reason: string;
    owner: string;
    due_date: string;
  };
};
export type ImpactReceipt = {
  created: Pick<ImpactSource, 'id' | 'title' | 'status'>[];
  existing: Pick<ImpactSource, 'id' | 'title' | 'status'>[];
  created_count: number;
  existing_count: number;
};
export type ListPage<T> = { items: T[]; total: number };
export const statuses = (key: string) => copy.statuses[key as keyof typeof copy.statuses] ?? key;
export function pageIndex(value: string | null) {
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : 1;
}
export function beijingDay(offset: number) {
  const value = new Date(Date.now() + offset * 86400000);
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(value);
}
