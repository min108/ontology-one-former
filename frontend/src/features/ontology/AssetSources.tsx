import { Button } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import type { JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { FoldRow } from '../../ui';
import { SourceEvidence } from '../build/SourceEvidence';
import { sourceDescription } from '../build/businessText';
import { isAnchoredEvidence } from '../build/model';
import type { Evidence } from '../build/shared';
import { objectValue } from './DraftField';
import { fieldText, type RecordData } from './assetRecord';

const c = terms.labels;
function sourceLink(ref: Record<string, JsonValue>, id: string) {
  const stored = typeof ref.href === 'string' ? ref.href : '';
  const path = /^\/(materials|datasets|assets)\/[^/?#]+$/.test(stored)
    ? stored
    : (ref.kind === 'dataset' ? '/datasets/' : '/materials/') + encodeURIComponent(id);
  const query = new URLSearchParams();
  const values = {
    locator: ref.locator ?? ref.source_locator,
    chunk: ref.chunk_id,
    anchor: ref.anchor_id,
    quote: ref.anchor_id ? undefined : ref.quote,
    source_version: ref.source_version,
  };
  for (const [key, v] of Object.entries(values))
    if (typeof v === 'string' || typeof v === 'number') query.set(key, String(v));
  return path + (query.size ? '?' + query : '');
}
export function AssetSources({ record }: { record: RecordData }) {
  const p = record.payload,
    fallback = p.source_id || p.law_id || p.regulation_id;
  const refs =
    Array.isArray(p.source_refs) && p.source_refs.length
      ? p.source_refs
      : typeof fallback === 'string'
        ? [
            {
              material_id: fallback,
              title: p.source_title || p.basis || fallback,
              locator: p.source_locator || p.clause || '',
            },
          ]
        : [];
  const [selected, setSelected] = useState<Evidence>();
  return (
    <>
      <FoldRow title={c.r12_asset_sources} summary={String(refs.length)}>
        {refs.map((v, i) => {
          const ref = objectValue(v),
            id = fieldText(ref.material_id || ref.source_id || ref.id);
          return (
            <article key={i}>
              {id && <Link to={sourceLink(ref, id)}>{fieldText(ref.title) || id}</Link>}
              <p>{sourceDescription(v)}</p>
              {!isAnchoredEvidence(v) && Boolean(ref.quote || ref.excerpt) && (
                <blockquote>{fieldText(ref.quote || ref.excerpt)}</blockquote>
              )}
              {isAnchoredEvidence(v) && (
                <Button onClick={() => setSelected(v)}>{c.r3_main_view_original}</Button>
              )}
            </article>
          );
        })}
        {typeof p.source_url === 'string' && /^https?:\/\//i.test(p.source_url) && (
          <a href={p.source_url} target="_blank" rel="noreferrer">
            {c.r12_asset_source_site}
          </a>
        )}
        {typeof (p.law_id ?? p.regulation_id) === 'string' && (
          <Link to={sourceLink({ locator: p.clause ?? '' }, String(p.law_id ?? p.regulation_id))}>
            {c.r12_asset_law_source}
          </Link>
        )}
      </FoldRow>
      <SourceEvidence source={selected} onClose={() => setSelected(undefined)} />
    </>
  );
}
