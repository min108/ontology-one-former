import { api } from '../../api/client';
import { terms } from '../../i18n/zh-CN';

export type Assistant = 'builder' | 'analyst';
export type Value = string | number | boolean | null | Value[] | { [key: string]: Value };
export interface Schema {
  type?: string;
  enum?: string[];
  anyOf?: Schema[];
  default?: Value;
  description?: string;
  format?: string;
  items?: Schema;
  $ref?: string;
}
export interface Tool {
  id: string;
  title: string;
  level: string;
  schema: { properties: Record<string, Schema>; required?: string[] };
}
export interface Chat {
  id: string;
  assistant: Assistant;
  title: string;
  status: string;
  updated_at: string;
}
export interface Pending {
  id: string;
  capability_id: string;
  level: 'L1' | 'L2';
  status: string;
  arguments?: Record<string, Value>;
  impact?: { direct: number; indirect: number; dependent_modules: number; truncated: boolean };
  impact_changed?: boolean;
  expires_at?: string;
  renewable?: boolean;
  renewed_run_id?: string;
}
export interface Receipt {
  id: string;
  capability?: string;
  as_of?: string;
  status?: string;
  summary?: Record<string, Value>;
  sources?: { kind: string; id: string; title?: string; href?: string; chunk_id?: string; version: number }[];
}
export interface Run {
  answer?: {
    conclusion: string;
    excerpts?: { title: string; locator: string; text: string; href: string; receipt_id: string }[];
    facts: {
      label: string;
      value: string | number | boolean;
      unit?: string;
      display_amount?: string;
      subject?: string;
      receipt_id?: string;
    }[];
    row_locations?: {
      sheet: string;
      source_row: number;
      href: string;
      outcome?: string | null;
      receipt_id: string;
    }[];
    sources: {
      receipt_id: string;
      capability: string;
      as_of: string;
      sources: {
        kind: string;
        id: string;
        title?: string;
        href?: string;
        chunk_id?: string;
        version: number;
      }[];
    }[];
    limitations: string[];
    next: string[];
  };
  id: string;
  stage_message: string;
  status: string;
  steps: { id: string; title: string; status: string }[];
  actions: Pending[];
  receipts: Receipt[];
}
export interface Detail extends Chat {
  attachments: { id: string; filename: string; size_bytes: number; status: string; material_id?: string }[];
  context: { entity_id?: string; scenario_id?: string };
  messages: { id: string; text: string; role: string; run_id: string; created_at: string }[];
  runs: Run[];
}
export type AssistantScene = {
  scenario_id: string;
  version: number;
  consultation_members: { id: string; label: string }[];
};
export interface Directory {
  scene?: AssistantScene;
  table_analysis_enabled?: boolean;
  items: Chat[];
  tools: Tool[];
}
export const busyRun = (status: string) => ['queued', 'running', 'waiting_user'].includes(status);
export function nextRunCheck(runs: Run[], now = Date.now()): number | false {
  if (runs.some((run) => run.status === 'queued' || run.status === 'running')) return 1500;
  const deadlines = runs
    .filter((run) => run.status === 'waiting_user')
    .flatMap((run) =>
      run.actions
        .filter((action) => action.status === 'pending' && action.expires_at)
        .map((action) => Date.parse(action.expires_at!))
        .filter(Number.isFinite),
    );
  return deadlines.length ? Math.min(2147483647, Math.max(1000, Math.min(...deadlines) - now + 100)) : false;
}
export async function read<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await api<{ data: T }>('/v2/agent/' + path, { signal })).data;
}
export async function write<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return (await api<{ data: T }>('/v2/agent/' + path, { method: 'POST', body: JSON.stringify(body), signal }))
    .data;
}
const c = terms.labels;
const names: Record<string, string> = {
  q: c.r7_keyword,
  entity_id: c.r7_element_id,
  material_id: c.r7_material_id,
  title: c.r6_scene_name,
  proposition: c.r6_proposition,
  object_type: c.r7_object_type,
  rule_id: c.r7_rule_id,
  metric_id: c.r7_metric_id,
  limit: c.r7_limit,
  run_id: c.r7_run_id,
  scenario_id: c.r7_scenario_id,
  conversation_id: c.r7_conversation_id,
  attachment_id: c.r7_attachment_id,
  dataset_id: c.r7_dataset_id,
  sheet: c.r7_sheet,
  version: c.r7_version,
  changeset_id: c.r7_changeset,
  grain: c.r6_grain,
  text: c.r7_question,
  reason: c.r8_reason,
  total: c.r7_total,
  returned: c.r7_returned,
  scanned_rows: c.r7_scanned,
  matched_rows: c.r7_matched,
  skill_id: c.r12_managed_skill,
  before: c.r12_entrypoint_before,
  after: c.r12_entrypoint_after,
  count: c.r7_count,
  direct: c.r12_impact_direct,
  indirect: c.r12_impact_indirect,
  dependent_modules: c.r12_impact_modules,
  status: c.r7_status,
  pass: c.r7_pass,
  violate: c.r7_violate,
  needs_review: c.r7_needs_review,
  not_applicable: c.r7_na,
  value: c.r7_value,
};
export const nameOf = (key: string) => names[key] || key;
export const labels: Record<string, string> = {
  active: c.r7_active,
  archived: c.r7_archived,
  ready: c.r7_ready,
  completed: c.r7_complete,
  waiting_user: c.r7_pending,
  expired: c.r9_outdated,
  running: c.r7_running,
  queued: c.r7_queued,
  failed: c.r7_failed,
  partial: c.r7_partial,
  cancelled: c.r7_cancelled,
  executed: c.r7_complete,
  confirmed: c.r7_confirmed,
};
export function scalar(value: Value): string {
  if (value === null) return '—';
  if (typeof value === 'boolean') return value ? c.r7_yes : c.r7_no;
  if (typeof value === 'object') return JSON.stringify(value);
  return labels[String(value)] || String(value);
}
export function routeFor(tool: string, id: string, objectType?: string) {
  const safe = encodeURIComponent(id);
  if (tool.startsWith('binding.') && objectType)
    return '/ontology/objects/' + encodeURIComponent(objectType) + '?binding_review=' + safe;
  if (id.startsWith('CS-')) return '/build/changesets/' + safe;
  if (id.startsWith('EXP-')) return '/build/sources?tab=interviews&session=' + safe;
  if (tool === 'authority.draft') return '/authority/' + safe;
  if (tool.startsWith('skill.') || id.startsWith('SKILL-') || id.startsWith('SK-'))
    return '/build/skills/' + safe;
  if (tool.startsWith('recipe.')) return '/build/intake?run=' + safe;
  if (tool.startsWith('scenario.')) return '/build/scenarios/' + safe;
  if (tool.startsWith('changeset.')) return '/build/changesets/' + safe;
  if (tool.startsWith('dataset.')) return '/build/ledgers/' + safe;
  return '/ontology/elements/' + safe;
}
export const assistantHref = (assistant: Assistant) =>
  assistant === 'builder' ? '/build/assistant' : '/apply/assistant';
