import { terms } from '../../i18n/zh-CN';
export const f = terms.federation;
export const levels = [f.s0, f.s1, f.s2, f.s3];
export const names = (key: string) => (f as Record<string, string>)[key] || key;
export type Element = {
  id: string;
  title: string;
  definition: string;
  group_key: string;
  kind: string;
  institution: string;
  module: string;
  level: number;
  release?: string;
  entity_id?: string;
};
export type Part = {
  id: string;
  tenant_id: string;
  institution: string;
  name: string;
  level: number;
  data_level: number;
  release_version: string;
};
export type Catalogue = {
  items: Element[];
  nodes: { id: string; title: string; kind: string }[];
  edges: { source: string; target: string; type: string }[];
  modules: Part[];
  effective_scope: string[];
  omitted: number;
  tombstones: { name: string; reason: string; withdrawn_at: string }[];
};
export type Local = {
  id: string;
  name: string;
  current_release_id: string | null;
  version: string;
  sharing_level: number;
  sensitive: { entity_id: string; title: string }[];
};
export type Work = {
  modules: Local[];
  domains: { code: string; name: string; status: string }[];
  batches: { batch_id: string; tenant_id: string; stage: string }[];
  steward: boolean;
  group_core: boolean;
  institutions: { id: string; name: string }[];
  core: { key: string; name: string; kind: string; entity_id?: string }[];
  core_release?: { id: string; status: string };
  published_parts: Part[];
};
export type File = {
  batch_id: string;
  tenant_id: string;
  revision: number;
  stage: string;
  modules: {
    id: string;
    name: string;
    module_id: string;
    release_version: string;
    elements: number;
    excluded: number;
  }[];
  alignments: {
    id: string;
    entity_id: string;
    title: string;
    group_element_key: string;
    relation: string;
    status: string;
    reason: string;
  }[];
  conflicts: {
    id: string;
    type: string;
    description: string;
    status: string;
    resolution: string;
    refs: { local: string; target_title: string };
  }[];
  timeline: { stage: string; at: string; reason: string }[];
};
