import { AskInbox } from '../build/scenarios/Guidance';
import { NextWork } from '../build/sources/SourceDesk';
import { useState, type ReactNode } from 'react';
import { Input } from 'antd';
import { Link, useNavigate } from 'react-router-dom';
import { useQueries } from '@tanstack/react-query';
import type { ElementListResult } from '../../api/generated/types';
import { api } from '../../api/client';
import { workspaceQueryKey } from '../../api/query';
import { PageHeader, PageLayout, KindTag } from '../../ui';
import { terms } from '../../i18n/zh-CN';
import { ResourceState, useResource } from '../admin/shared';
import { readRecent } from './recent';
import type { HomeScope } from './intake';
import styles from './Home.module.css';

const copy = terms.labels;
export function ReaderHome({ scope }: { scope: HomeScope }) {
  return (
    <PageLayout variant="workbench" header={<PageHeader title={copy.home} />}>
      <ReaderContent scope={scope} />
    </PageLayout>
  );
}
export function ReaderContent({ scope, children }: { scope: HomeScope; children?: ReactNode }) {
  const navigate = useNavigate();
  const [text, setText] = useState('');
  const overview = useResource<ElementListResult>('/v2/elements?pillar=asset&status=published&page_size=5');
  const reports = useResource<{ data: { items: { id: string; title: string }[] } }>('/v2/artifacts');
  const ids = Array.from(
    new Set(
      readRecent(scope).flatMap((visit) => {
        const match = /^\/(?:ontology\/elements|assets|materials)\/([^/?#]+)/.exec(visit.href);
        if (!match) return [];
        try {
          return [decodeURIComponent(match[1])];
        } catch {
          return [];
        }
      }),
    ),
  ).slice(0, 8);
  const recent = useQueries({
    queries: ids.map((id) => ({
      queryKey: workspaceQueryKey(scope.tenantId, scope.scopeKey, 'reader-recent', scope.userId, id),
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const params = new URLSearchParams({ q: id, pillar: 'all', status: 'published', page_size: '1' });
        const found = await api<ElementListResult>('/v2/elements?' + params, { signal });
        return found.data.items.find((row) => row.id === id && row.status === 'published') ?? null;
      },
      retry: false,
      staleTime: 0,
    })),
  }).flatMap((q) => (q.isSuccess && q.isFetchedAfterMount && !q.isFetching && q.data ? [q.data] : []));
  const href = (id: string, kind: string) =>
    (kind === 'material' ? '/materials/' : '/ontology/elements/') + encodeURIComponent(id);
  return (
    <>
      {children}
      <section className={styles.card}>
        <h2>{copy.r4bl_ask_search}</h2>
        <Input.Search
          aria-label={copy.r2_catalog_search}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onSearch={(q) => navigate('/ontology/catalog?' + new URLSearchParams({ q }))}
        />
        <Link to={'/apply/assistant?' + new URLSearchParams({ q: text })}>{terms.actions.r2_ask}</Link>
      </section>
      <div className={[styles.columns, styles['reader-columns']].join(' ')}>
        <section className={styles.card}>
          <h2>{copy.r4bl_reader_overview}</h2>
          {!overview.data || overview.error ? (
            <ResourceState error={overview.error} reload={overview.reload} />
          ) : (
            <>
              <p>{copy.r3_main_catalog_total.replace('{count}', String(overview.data.data.total))}</p>
              <ul className={styles.links}>
                {overview.data.data.items.map((e) => (
                  <li key={e.id}>
                    <Link to={href(e.id, e.kind)}>{e.title}</Link>
                    <KindTag kind={e.kind} />
                  </li>
                ))}
              </ul>
              <Link to="/ontology/catalog">{copy.r4bl_browse}</Link>
            </>
          )}
        </section>
        <section className={styles.card}>
          <h2>{copy.home_recent}</h2>
          {recent.length ? (
            <ul className={styles.links}>
              {recent.map((e) => (
                <li key={e.id}>
                  <Link to={href(e.id, e.kind)}>{e.title}</Link>
                </li>
              ))}
            </ul>
          ) : (
            <p>{copy.r4bl_recent_empty}</p>
          )}
        </section>
      </div>
      <section className={styles.card}>
        <h2>{copy.r11_reports}</h2>
        {reports.error || !reports.data ? (
          <ResourceState error={reports.error} reload={reports.reload} />
        ) : reports.data.data.items.length ? (
          <ul className={styles.links}>
            {reports.data.data.items.slice(0, 5).map((item) => (
              <li key={item.id}>
                <Link to={'/apply/artifacts/' + encodeURIComponent(item.id)}>{item.title}</Link>
              </li>
            ))}
          </ul>
        ) : (
          <p>{copy.r11_reports_empty}</p>
        )}
        <Link to="/showcase">{copy.r11_tour}</Link>
      </section>
      <NextWork />
      <AskInbox />
    </>
  );
}
