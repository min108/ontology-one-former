import type { JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { fields, fieldText, type RecordData } from './assetRecord';

const c = terms.labels;
// The archive contains both current field names and the original spreadsheet headers.
const details: Record<string, string[][]> = {
  data: [
    [c.r12_record_category, 'category', c.r12_record_category],
    [c.r12_record_subcategory, 'subcategory', c.r12_record_subcategory],
    [c.r12_record_data_form, 'data_form', c.r12_record_data_form],
    [c.r12_asset_owner, 'ownership', c.r12_asset_owner],
    [c.r12_edit_data_format, 'format', c.r12_edit_data_format],
    [c.r12_edit_data_constraints, 'constraints', c.r12_edit_data_constraints],
    [c.r12_edit_data_standard_basis, 'standard_basis', c.r12_edit_data_standard_basis],
    [c.r12_record_sensitivity, 'sensitivity', c.r4bl_sensitivity, c.r12_record_sensitivity],
    [c.r4bl_field_definition, 'definition', c.r12_record_definition_alias1, c.r4bl_field_definition],
    [c.r12_record_positive_example, 'positive_example', c.r12_record_positive_example],
    [c.r12_record_negative_example, 'negative_example', c.r12_record_negative_example],
  ],
  rule: [
    [c.r12_asset_ruletype, 'rule_type', c.r12_asset_ruletype],
    [c.r12_asset_source, 'asset_source', c.r12_asset_source],
    [c.r12_record_scope, 'scope', c.r12_edit_rule_scope, c.r12_record_scope],
    [c.r12_edit_rule_conditions, 'conditions', c.r3_main_conditions, c.r12_edit_rule_conditions],
    [c.r12_edit_rule_exceptions, 'exceptions', c.r4_rule_exceptions, c.r12_edit_rule_exceptions],
    [
      c.r12_edit_rule_review_note,
      'review_note',
      'verification_note',
      c.r12_record_review_note_alias2,
      c.r12_edit_rule_review_note,
    ],
    [c.r12_record_basis, 'basis', c.r12_asset_law, c.r12_record_basis],
    [c.r12_record_clause, 'clause', c.r12_record_clause_alias1, c.r12_record_clause],
    [c.r12_record_authority, 'authority', c.r12_record_authority_alias1, c.r12_record_authority],
    [c.r12_record_law_id, 'law_id', c.r12_record_law_id],
    [c.r2_card_field_effective_from, 'effective_from', c.r2_card_field_effective_from],
    [c.r12_record_effective_to, 'effective_to', c.r12_record_effective_to_alias1, c.r12_record_effective_to],
    [
      c.r12_record_legal_status,
      'legal_status',
      'temporal_status',
      'validity',
      c.r12_record_legal_status_alias3,
      c.r12_record_legal_status,
    ],
    [c.r12_record_version_info, 'version_info', 'version_note', c.r4bl_changelog, c.r12_record_version_info],
    [
      c.r12_record_original_text,
      'original_text',
      c.r12_record_original_text_alias1,
      'content',
      c.r12_record_original_text,
    ],
    [c.r12_record_temporal_note, 'temporal_note', 'applicability_note', c.r12_record_temporal_note],
  ],
  skill: [
    [c.r12_record_skill_type, 'skill_type', c.r12_record_skill_type],
    [c.r12_record_category, 'category', c.r12_asset_business, c.r12_record_category],
    [c.r12_edit_skill_maturity, 'maturity', c.r12_edit_skill_maturity],
    [c.r12_edit_rule_scope, 'scope', 'applicability', c.r12_edit_rule_scope],
    [c.r12_record_parameters, 'parameters', 'params', c.r12_record_parameters],
    [c.r12_record_boundary, 'boundary', 'limitations', 'review_note', c.r12_record_boundary],
    [c.r12_record_package_name, 'package_name', c.r12_record_package_name],
    [c.r12_record_package_revision, 'package_revision', c.r12_record_package_revision],
    [c.r2_card_field_scenario, 'scenario', c.r12_record_scenario_alias1, 'content', c.r2_card_field_scenario],
    [c.r12_record_inputs, 'inputs', c.r12_record_inputs_alias1, c.r12_record_inputs],
    [c.r12_edit_skill_method, 'method', c.r12_edit_skill_method, 'steps'],
    [
      c.r12_edit_skill_conditions,
      'conditions',
      c.r12_record_conditions_alias1,
      'criteria',
      c.r12_edit_skill_conditions,
    ],
    [c.r12_record_outputs, 'outputs', c.r12_record_outputs_alias1, 'output', c.r12_record_outputs],
    [c.r12_edit_case_next_action, 'follow_up', 'next_action', c.r12_edit_case_next_action],
  ],
  knowledge: [
    [c.r12_edit_knowledge_knowledge_type, 'knowledge_type', c.r12_edit_knowledge_knowledge_type],
    [c.r2_card_field_scenario, 'scenario', 'scope', c.r2_card_field_scenario],
    [c.r12_edit_knowledge_boundary, 'boundary', c.r12_record_boundary_alias1, c.r12_edit_knowledge_boundary],
    [
      c.r12_record_counterexample,
      'counterexample',
      'negative_example',
      c.r12_record_negative_example,
      c.r12_record_counterexample,
    ],
    [
      c.r12_edit_knowledge_key_points,
      'key_points',
      c.r12_record_key_points_alias1,
      c.r12_edit_knowledge_key_points,
    ],
    [c.r12_edit_knowledge_lessons, 'lessons', 'learning', c.r12_edit_knowledge_lessons],
    [c.r12_record_unanswered_dimensions, 'unanswered_dimensions', c.r12_record_unanswered_dimensions],
  ],
  analysis: [
    [c.r12_record_total_rows, 'total_rows', c.r12_record_total_rows],
    [c.r12_record_normal_rows, 'normal_rows', c.r12_record_normal_rows],
    [c.r12_record_finding_count, 'finding_count', c.r12_record_finding_count],
    [c.r12_record_affected_rows, 'affected_rows', c.r12_record_affected_rows],
    [c.r12_record_insufficient_rows, 'insufficient_rows', c.r12_record_insufficient_rows],
    [c.r12_record_as_of, 'as_of', c.r12_record_as_of],
    [c.r12_record_fields, 'fields', c.r12_record_fields],
    [c.r12_record_boundary, 'boundary', c.r12_record_boundary],
    [c.r12_record_insufficient, 'insufficient', c.r12_record_insufficient],
  ],
  case: [
    [c.r12_edit_case_evidence_status, 'evidence_status', c.r12_edit_case_evidence_status],
    [c.r12_record_owner, 'owner', c.r12_record_owner],
    [c.r12_record_category, 'category', 'issue_type', c.r12_record_category],
    [c.r12_record_stage, 'stage', c.r12_record_stage],
    [c.r12_record_normal_explanation, 'normal_explanation', c.r12_record_normal_explanation],
    [c.r12_record_conclusion, 'conclusion', 'result', c.r12_record_conclusion],
    [c.r12_record_boundary, 'boundary', 'missing_evidence', 'limitations', c.r12_record_boundary],
    [c.r12_record_next_action, 'next_action', 'follow_up', c.r12_record_next_action],
    [c.r12_edit_case_scenario, 'scenario', 'context', 'background', c.r12_edit_case_scenario],
    [c.r12_record_findings, 'findings', 'content', 'facts', c.r12_record_findings],
    [c.r12_record_steps, 'steps', 'analysis', 'verification_steps', c.r12_record_steps],
  ],
  organization: [
    [c.r12_record_level, 'level', 'org_level', c.r12_record_level],
    [c.r12_record_organization_type, 'organization_type', 'org_type', 'type', c.r12_record_organization_type],
    [c.r12_record_business_line, 'business_line', 'sector', c.r12_record_business_line],
    [c.r12_record_responsibilities, 'responsibilities', c.r12_record_responsibilities],
    [
      c.r12_edit_organization_description,
      'description',
      'content',
      'profile',
      c.r12_edit_organization_description,
    ],
  ],
  other: [
    [c.r12_record_category, 'category', 'type', 'material_type', c.r12_record_category],
    [c.r12_edit_rule_scope, 'scope', c.r12_edit_rule_scope],
    [c.r4bl_changelog, 'version_info', c.r4bl_changelog],
    [c.r12_edit_task_owner, 'owner', c.r12_edit_task_owner],
    [c.r12_record_next_action, 'next_action', c.r12_record_next_action],
    [
      c.r4a1_legacy_content,
      'content',
      'body',
      'description',
      'instruction',
      'context',
      c.r4a1_legacy_content,
    ],
  ],
};

export const insightLabels: Record<string, string> = {
  initial_signal: c.r12_insight_initial_signal,
  signals: c.r12_insight_initial_signal,
  evidence_path: c.r12_insight_evidence_path,
  evidence: c.r12_insight_evidence,
  key_distinction: c.r12_insight_key_distinction,
  alternative_explanation: c.r12_insight_alternative_explanation,
  alternatives: c.r12_insight_alternatives,
  missing_evidence: c.r12_record_unanswered_dimensions,
  review_conclusion: c.r12_insight_review_conclusion,
  reuse_boundary: c.r4bl_field_boundary,
  context: c.r12_insight_context,
  steps: c.r12_edit_knowledge_steps,
  boundary: c.r4bl_field_boundary,
};

export function readingFields(record: RecordData) {
  const p = record.payload;
  const group =
    p.record_type === 'analysis_run' ? 'analysis' : record.kind === 'issue' ? 'case' : record.kind;
  const result: { label: string; value: JsonValue }[] = [];
  const seen = new Set<string>();
  for (const [label, ...keys] of details[group] ?? details.other) {
    const key = keys.find((k) => fieldText(p[k]).trim());
    if (key && !seen.has(key)) {
      result.push({ label, value: p[key] });
      seen.add(key);
    }
  }
  for (const [key, label] of fields[record.kind] ?? []) {
    if (group === 'analysis' && key === 'findings') continue;
    if (!seen.has(key) && fieldText(p[key]).trim()) result.push({ label, value: p[key] });
  }
  if (
    record.kind === 'knowledge' &&
    p.structured_insights &&
    typeof p.structured_insights === 'object' &&
    !Array.isArray(p.structured_insights)
  ) {
    for (const [key, value] of Object.entries(p.structured_insights)) {
      if (fieldText(value).trim()) result.push({ label: insightLabels[key] ?? key, value });
    }
  }
  return result;
}
