import { terms } from '../../../i18n/zh-CN';
import { formatDateTime } from '../../../ui/dateTime';
export const c = terms.integrations,
  l = terms.labels;
export type Tool = { name: string; title: string; description: string; version: 'v1' | 'v2' };
export type Credential = {
  id: string;
  prefix: string;
  expires_at: string;
  created_at: string;
  last_used_at: string | null;
  usable: boolean;
  unusable_reason?: string;
};
export type Application = {
  id: string;
  tenant_id: string;
  name: string;
  description: string;
  delegate_user_id: string;
  delegate_username: string;
  enabled: boolean;
  version: number;
  tool_scopes: string[];
  mapping_ids: string[];
  credentials: Credential[];
  recent_calls?: { total: number; failed: number; last_call: string | null };
};
export type Issued = { application: Application; credential: { token: string; expires_at: string } };
export type Options = {
  users: { id: string; username: string; display_name: string; role: string }[];
  mappings: { id: string; title: string; source_title: string }[];
  tools: Tool[];
};
export type Directory = {
  items: Application[];
  tools: Tool[];
  endpoint: string;
  limits: {
    timeout_ms: number;
    max_concurrent_per_process: number;
    max_rows: number;
    max_join_keys: number;
    max_result_bytes: number;
  };
};
export const date = (time: string | null | undefined) => formatDateTime(time);
export function state(x: Credential) {
  const labels: Record<string, string> = {
    revoked: c.revoked,
    expired: c.expired,
    application_disabled: c.disabledKey,
    delegate_changed: c.delegateChanged,
  };
  return x.usable ? c.valid : (labels[x.unusable_reason ?? ''] ?? c.invalid);
}
