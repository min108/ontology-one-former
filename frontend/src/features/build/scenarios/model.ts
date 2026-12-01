import { terms } from '../../../i18n/zh-CN';
import { useRead } from '../../ontology/objects/model';
export const c = terms.labels;
export const stepNames = [c.r6_step1, c.r6_step2, c.r6_step3, c.r6_step4, c.r6_step5];
export const labels: Record<string, string> = {
  owner: c.r6_owner,
  builder: c.r6_builder,
  contributor: c.r6_contributor,
  drafting: c.r6_drafting,
  building: c.r6_building,
  online: c.r6_online,
  merging: c.r6_merging,
  suspended: c.r6_suspended,
  basis: c.r6_basis,
  check: c.r6_check,
  compute: c.r6_compute,
  advise: c.r6_advise,
  open: c.r6_open,
  resolved: c.r6_resolved,
  limitation: c.r6_limitation,
};
export type ShortScene = {
  id: string;
  title: string;
  proposition: string;
  lifecycle: string;
  current_step: number;
  membership: string;
  state_version: number;
};
export type Person = { id: string; label: string; display_name: string; role: string };
export type Step = { key: string; name: string; actors: { note?: string }[]; confirmed: boolean };
export type Dossier = ShortScene & {
  goal: string;
  scope_in: string;
  scope_out: string;
  start_event: string;
  end_result: string;
  module_id: string;
  project_id: string;
  process_id?: string;
  maintainer_user_id: string;
  tasks: { id: string; title: string; status: string }[];
  task_types: { value: string; label: string }[];
  transfer?: string;
  permissions: string[];
  steps: Step[];
  people: Person[];
  active_members: { id: string; label: string; role: string }[];
  members: { user_id: string; role: string; status: string }[];
  problems: { id: number; status: string; title: string; priority: number; step_keys: string[] }[];
  usages: {
    id: number;
    question: string;
    usage_type: string;
    acceptance: { text: string };
    human_decisions: string[];
    problem_ids: number[];
  }[];
  open_items: { id: number; description: string; status: string; resolution: string }[];
  asks: import('./Guidance').Ask[];
  decisions: {
    id: string;
    context: string;
    text: string;
    speaker_label: string;
    speaker_id: string;
    is_decision: boolean;
    withdrawn_at?: string;
  }[];
  followups: { id: number; description: string; owner_user_id: string; due_date: string }[];
  refs: { id: string; title: string; kind: string; status: string }[];
  acceptances: { id: number; summary: string; status: string }[];
};
export type Act = (
  name: string,
  body: Record<string, unknown>,
  confirmation?: { title: string; impact: string },
) => void | Promise<boolean>;

export function useSceneDossier(id: string, enabled = true) {
  return useRead<Dossier>('scenario.get', { scenario_id: id }, enabled);
}
