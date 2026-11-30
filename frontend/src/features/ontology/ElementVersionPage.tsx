import { Link } from 'react-router-dom';
import type { ElementDetailResult, ShelfDetail } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { PageHeader, PageLayout, StatusTag } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import styles from '../build/Build.module.css';
import { Snapshot } from './ElementGovernance';
const c = terms.labels;
export function ElementVersionPage({
  id,
  version,
  collection,
}: {
  id: string;
  version: number;
  collection: string;
}) {
  const valid = Number.isSafeInteger(version) && version > 0;
  const detail = useResource<ElementDetailResult>(
    '/v2/elements/' + encodeURIComponent(id),
    valid && !collection,
  );
  const shelf = useResource<ShelfDetail>(
    '/v2/knowledge/collections/' +
      encodeURIComponent(collection) +
      '?' +
      new URLSearchParams({ state: 'all', article_id: id }),
    valid && !!collection,
  );
  const row = detail.data?.data.versions.find((r) => r.version === version && r.snapshot);
  const live = detail.data?.data.entity;
  const current = live?.version === version ? live : undefined;
  const article =
    shelf.data?.reading?.version === version && shelf.data.reading.id === id ? shelf.data.reading : undefined;
  const resource = collection ? shelf : detail;
  const title =
    article?.title ??
    (typeof row?.snapshot?.title === 'string' ? row.snapshot.title : current?.title) ??
    c.r4bl_snapshot;
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={title}
          back={
            collection
              ? { label: c.r4bl_collections, href: '/ontology/collections/' + encodeURIComponent(collection) }
              : undefined
          }
          status={valid ? 'v' + version : undefined}
        />
      }
    >
      {!resource.error && !resource.data && valid ? (
        <ResourceState reload={resource.reload} />
      ) : article ? (
        <article className={styles.card}>
          <StatusTag status={article.status} />
          <p>{article.summary}</p>
          {article.chapters.length ? (
            article.chapters.map((s, i) => (
              <section key={i} id={'chapter-' + (i + 1)}>
                <h2>{s.title}</h2>
                <p className={styles.paragraph}>{s.content}</p>
              </section>
            ))
          ) : (
            <p className={styles.paragraph}>{article.content}</p>
          )}
        </article>
      ) : row ? (
        <Snapshot row={row} />
      ) : current ? (
        <article className={styles.card}>
          <StatusTag status={current.status} />
          <p>{current.summary}</p>
          <p className={styles.paragraph}>
            {typeof current.payload.content === 'string' ? current.payload.content : ''}
          </p>
        </article>
      ) : (
        <p role="status">{c.r12_asset_unavailable}</p>
      )}
      <Link to={'/ontology/elements/' + encodeURIComponent(id)}>{c.r12_asset_live}</Link>
    </PageLayout>
  );
}
