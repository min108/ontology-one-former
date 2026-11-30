import type { JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
const c = terms.labels;
export type RecordData = {
  id: string;
  kind: string;
  title: string;
  status: string;
  version: number;
  summary?: string;
  domain?: string;
  org_id?: string;
  payload: Record<string, JsonValue>;
  source_kind?: string;
};
export function inactiveAsset(payload: RecordData['payload']): boolean {
  return payload.active_asset === false || payload.active_asset === 0;
}
export const fields: Record<string, [string, string][]> = {
  data: [
    ['definition', c.r12_edit_data_definition],
    ['format', c.r12_edit_data_format],
    ['constraints', c.r12_edit_data_constraints],
    ['standard_basis', c.r12_edit_data_standard_basis],
    ['positive_example', c.r12_edit_data_positive_example],
    ['negative_example', c.r12_edit_data_negative_example],
  ],
  rule: [
    ['content', c.r12_edit_rule_content],
    ['scope', c.r12_edit_rule_scope],
    ['conditions', c.r12_edit_rule_conditions],
    ['exceptions', c.r12_edit_rule_exceptions],
    ['review_note', c.r12_edit_rule_review_note],
  ],
  skill: [
    ['scenario', c.r12_edit_skill_scenario],
    ['inputs', c.r12_edit_skill_inputs],
    ['method', c.r12_edit_skill_method],
    ['conditions', c.r12_edit_skill_conditions],
    ['outputs', c.r12_edit_skill_outputs],
    ['maturity', c.r12_edit_skill_maturity],
  ],
  knowledge: [
    ['knowledge_type', c.r12_edit_knowledge_knowledge_type],
    ['context', c.r12_edit_knowledge_context],
    ['content', c.r12_edit_knowledge_content],
    ['key_points', c.r12_edit_knowledge_key_points],
    ['steps', c.r12_edit_knowledge_steps],
    ['boundary', c.r12_edit_knowledge_boundary],
    ['counterexample', c.r12_edit_knowledge_counterexample],
    ['lessons', c.r12_edit_knowledge_lessons],
  ],
  project: [
    ['objective', c.r12_edit_project_objective],
    ['scope', c.r12_edit_project_scope],
    ['expected_outputs', c.r12_edit_project_expected_outputs],
  ],
  task: [
    ['instruction', c.r12_edit_task_instruction],
    ['owner', c.r12_edit_task_owner],
    ['due_date', c.r12_edit_task_due_date],
    ['checklist', c.r12_edit_task_checklist],
  ],
  case: [
    ['scenario', c.r12_edit_case_scenario],
    ['findings', c.r12_edit_case_findings],
    ['evidence_status', c.r12_edit_case_evidence_status],
    ['conclusion', c.r12_edit_case_conclusion],
    ['next_action', c.r12_edit_case_next_action],
  ],
  issue: [
    ['findings', c.r12_edit_issue_findings],
    ['evidence_status', c.r12_edit_issue_evidence_status],
    ['conclusion', c.r12_edit_issue_conclusion],
    ['next_action', c.r12_edit_issue_next_action],
  ],
  organization: [
    ['description', c.r12_edit_organization_description],
    ['scope', c.r12_edit_organization_scope],
    ['business_focus', c.r12_edit_organization_business_focus],
  ],
};
export function fieldText(v: JsonValue | undefined): string {
  if (v === null || v === undefined) return '';
  if (Array.isArray(v)) return v.map(fieldText).filter(Boolean).join('\n');
  if (typeof v === 'object') return Object.values(v).map(fieldText).filter(Boolean).join(' · ');
  return String(v);
}
