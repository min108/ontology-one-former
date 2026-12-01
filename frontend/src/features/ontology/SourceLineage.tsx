import { Link } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { ResourceState, useResource } from '../admin/shared';
import styles from '../build/Build.module.css';

const c = terms.assetLineage;
type Mapping = {
  id: string;
  title: string;
  status: string;
  version: number;
  source_id: string;
  source_title: string;
  resource_id: string;
  resource_name: string;
  invalid_reason?: string;
  matched_fields?: { column: string }[];
  matched_relation_keys?: { column: string }[];
};
const names: Record<string, string> = c.states;
const reasons: Record<string, string> = c.reasons;

export default function SourceLineage({ assetId }: { assetId: string }) {
  const source = useResource<{ items: Mapping[] }>(
    '/sources/lineage/' + encodeURIComponent(assetId),
    Boolean(assetId),
  );
  return (
    <section className={styles.card} aria-label={c.title}>
      <h2>{c.title}</h2>
      <p className={styles.muted}>{c.guide}</p>
      {source.error || !source.data ? (
        <ResourceState error={source.error} reload={source.reload} />
      ) : source.data.items.length ? (
        source.data.items.map((item) => {
          const columns = [
            ...new Set(
              [...(item.matched_fields ?? []), ...(item.matched_relation_keys ?? [])]
                .map((field) => field.column)
                .filter(Boolean),
            ),
          ];
          return (
            <article key={item.id} className={styles.card}>
              <h3>{item.title || c.mapping}</h3>
              <p>
                {item.source_title || item.source_id} / {item.resource_name || item.resource_id}
              </p>
              <p>
                {names[item.status] ?? terms.labels.unknown_status} · v{item.version}
              </p>
              {columns.length > 0 && (
                <p>
                  {c.columns} · {columns.join('、')}
                </p>
              )}
              {item.invalid_reason && <p role="status">{reasons[item.invalid_reason] ?? c.unknownReason}</p>}
              <Link
                to={
                  '/data-sources/' +
                  encodeURIComponent(item.source_id) +
                  '?' +
                  new URLSearchParams({ mapping: item.id })
                }
              >
                {c.inspect}
              </Link>
            </article>
          );
        })
      ) : (
        <p>
          {c.empty} <Link to="/data-sources">{c.manage}</Link>
        </p>
      )}
    </section>
  );
}
