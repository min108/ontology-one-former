import { useQuery } from '@tanstack/react-query';
import { invokeCapability } from '../../../api/client';
import { useBuildIdentity } from '../../build/shared';
import { useSessionStore } from '../../../state/session';
import { terms } from '../../../i18n/zh-CN';

export const c = terms.labels;
export type Scalar = string | number | boolean | null;
export type Property = { key: string; name: string; datatype: string; unit?: string };
export type Source = {
  source_kind: 'dataset' | 'source_mapping';
  source_id: string;
  sheet_name: string;
  title: string;
};
export type Check = {
  passed: boolean;
  scanned_rows: number;
  truncated: boolean;
  duplicates: number;
  missing_keys: number;
  properties: Record<string, { nonempty: number; nulls: number; converted: number }>;
};
export type Binding = Source & {
  id: string;
  version: number;
  key_columns: string[];
  status: string;
  validated: Check | null;
};
export type ObjectSchema = {
  id: string;
  title: string;
  summary: string;
  status: string;
  properties: Property[];
  identity: string[];
  bindings: Binding[];
  relations: { id: string; title: string; direction: 'forward' | 'reverse' }[];
  declarations: { id: string; title: string; kind: string }[];
};
export type ObjectRef = {
  object_type: string;
  binding_id: string;
  key: Record<string, Scalar>;
  row_ref: { dataset_id?: string; sheet?: string; row_no?: number; source_row?: number; mapping_id?: string };
};
export type Instance = { values: Record<string, Scalar>; object_ref: ObjectRef };
export type Receipt = {
  id: string;
  scanned_rows: number;
  matched_rows: number;
  evaluated_rows?: number;
  truncated: boolean;
  bindings: { id: string; source_id: string; source_version: number }[];
};
export type Page = { items: Instance[]; total: number; receipt: Receipt };
export type Groups = { items: Record<string, Scalar>[]; receipt: Receipt };
export const display = (value: Scalar | undefined) =>
  value === true
    ? terms.labels.r4a1_schema_yes
    : value === false
      ? terms.labels.r4a1_schema_no
      : value == null
        ? '—'
        : String(value);
export function invoke<T>(name: string, body: unknown, signal?: AbortSignal) {
  return invokeCapability<{ data: T }>(name, body, { signal }).then((r) => r.data);
}
export function useRead<T>(name: string, body: unknown, enabled = true, revision?: number) {
  const { key } = useBuildIdentity();
  const session = useSessionStore((s) => s.session);
  return useQuery({
    queryKey: ['r5-object', key, name, body, ...(revision === undefined ? [] : [revision])],
    queryFn: ({ signal }) => invoke<T>(name, body, signal),
    enabled: enabled && Boolean(session),
    gcTime: 0,
    retry: false,
  });
}
