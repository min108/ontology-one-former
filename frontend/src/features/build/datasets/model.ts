import { terms } from '../../../i18n/zh-CN';
export const c = terms.datasetLibrary;
export interface Ledger {
  id: string;
  org_id: string;
  title: string;
  status: string;
  source_kind: string;
  domain: string;
  updated_at: string;
  payload: {
    grain?: string;
    row_count: number;
    sheet_names: string[];
    batch_number?: number;
    analysis_readiness?: string;
  };
}
export interface Directory {
  items: Ledger[];
  total: number;
  stats: { datasets: number; organizations: number; rows: number; confirmed_mappings: number };
  organizations: { org_id: string; title: string; count: number }[];
}
export type PriorBatch = Pick<Ledger, 'id' | 'org_id' | 'title'>;
export const formatted = (value: number | undefined) => (value || 0).toLocaleString('zh-CN');
