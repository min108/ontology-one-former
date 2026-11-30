import { Alert, Button, Input, Select } from 'antd';
import type { TableColumnsType } from 'antd';
import { Link, useSearchParams } from 'react-router-dom';
import { lazy, Suspense, useState } from 'react';
import { terms } from '../../i18n/zh-CN';
import { useUiStore } from '../../state/ui';
import {
  PageHeader,
  PageLayout,
  DataTable,
  StatusTag,
  KindTag,
  StateBlock,
  LegacyBlock,
  formatDateTime,
} from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity, useLifetime } from '../build/shared';
import { apiBlob } from '../../api/client';
import { askHref, sentence } from '../build/model';
import { CatalogFilters, pillars, pillarKinds, type Pillar } from './CatalogFilters';
import { ManualAssetCreate } from './ManualAssetCreate';
import { elementHref } from './elementHref';
import styles from '../build/Build.module.css';

const copy = terms.labels;
const ImportControl = lazy(async () => ({
  default: (await import('@legacy/pages/Assets')).AssetImportControl,
}));
export const assetKinds = ['data', 'rule', 'skill', 'knowledge'] as const;
import type { ElementListItem as Item, ElementListResult } from '../../api/generated/types';

export default function CatalogPage() {
  const identity = useBuildIdentity();
  return <Catalog key={identity.key} />;
}
function Catalog() {
  const [params, setParams] = useSearchParams();
  const identity = useBuildIdentity();
  const professional = useUiStore((state) => state.viewMode === 'professional');
  const [text, setText] = useState(params.get('q') || '');
  const [exportError, setExportError] = useState('');
  const lifetime = useLifetime();
  async function downloadRecord(item: Item) {
    const signal = lifetime.current?.signal;
    setExportError('');
    try {
      const record = await apiBlob('/applications/' + encodeURIComponent(item.id) + '/export', { signal });
      if (signal?.aborted) return;
      const url = URL.createObjectURL(record),
        anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = item.title + '.json';
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (error) {
      if (!signal?.aborted) setExportError(error instanceof Error ? error.message : copy.r2_failure);
    }
  }
  const kind = params.get('kind') || '',
    page = Math.max(1, Number(params.get('page')) || 1);
  const pillar = Object.hasOwn(pillars, params.get('pillar') ?? '')
    ? (params.get('pillar') as Pillar)
    : 'asset';
  const filters = new URLSearchParams();
  for (const key of [
    'q',
    'kind',
    'module_id',
    'history',
    'status',
    'source_kind',
    'domain',
    'category',
    'subcategory',
    'authority',
    'basis',
    'asset_source',
    'ownership',
    'rule_type',
    'skill_type',
    'sensitivity',
    'record_type',
  ]) {
    const value = params.get(key);
    if (value) filters.set(key, value);
  }
  filters.set('pillar', pillar);
  filters.set('include_facets', 'true');
  filters.set('page', String(page));
  const query = useResource<ElementListResult>('/v2/elements?' + filters);
  function change(values: Record<string, string>) {
    const next = new URLSearchParams(params);
    next.delete('page');
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next);
  }
  function filter(q: string, value: string, nextPage = 1) {
    change({ q, kind: value, page: String(nextPage) });
  }
  const columns: TableColumnsType<Item> = [
    {
      key: 'name',
      title: copy.r3_main_catalog_name,
      render: (_, item) => <Link to={elementHref(item.id, item.kind, !identity.canRead)}>{item.title}</Link>,
    },
    {
      key: 'kind',
      title: copy.r3_main_catalog_kind,
      className: styles['kind-column'],
      render: (_, item) => <KindTag kind={item.kind} />,
    },
    {
      key: 'status',
      title: copy.r3_main_catalog_status,
      className: styles['status-column'],
      render: (_, item) => <StatusTag status={item.status} />,
    },
    {
      key: 'source',
      title: copy.r3_main_catalog_source,
      className: styles['source-column'],
      ellipsis: true,
      render: (_, item) => item.source_title || copy.r3_main_catalog_source_empty,
    },
    {
      key: 'updated',
      title: copy.r3_main_catalog_updated,
      className: styles['time-column'],
      render: (_, item) => (item.updated_at ? formatDateTime(item.updated_at) : copy.identity_not_recorded),
    },

    {
      key: 'actions',
      title: copy.r3_main_catalog_actions,
      className: styles['action-column'],
      render: (_, item) => (
        <div className={styles.actions}>
          <Link to={elementHref(item.id, item.kind, !identity.canRead)}>{copy.r3_main_catalog_open}</Link>
          {identity.canRead && params.get('record_type') === 'analysis_run' && item.kind === 'issue' && (
            <Button type="link" onClick={() => void downloadRecord(item)}>
              {copy.r4bl_export_record}
            </Button>
          )}
          {identity.canRead && item.status === 'published' && (
            <Link to={askHref(item.id)}>{copy.r3_main_ask}</Link>
          )}
        </div>
      ),
    },
    {
      key: 'version',
      title: copy.r3_main_catalog_version,
      className: styles['status-column'],
      render: (_, item) => (item.version ? `v${item.version}` : copy.identity_not_recorded),
    },
  ];
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={copy.r2_catalog_title}
          extra={
            <div className={styles.actions}>
              {identity.canRead && (
                <Link to={'/assets' + (kind ? '?kind=' + encodeURIComponent(kind) : '')}>
                  {copy.r4bl_legacy}
                </Link>
              )}
              <ManualAssetCreate kind={kind} catalog />
            </div>
          }
          lead={
            query.data ? sentence(copy.r3_main_catalog_total, { count: query.data.data.total }) : undefined
          }
        />
      }
    >
      <div className={styles.toolbar}>
        {exportError && <Alert type="error" role="alert" title={exportError} />}
        <Select
          aria-label={copy.r4bl_pillar}
          value={pillar}
          options={Object.entries(pillars).map(([value, label]) => ({ value, label }))}
          onChange={(value) =>
            setParams({ pillar: value, ...(params.get('q') ? { q: params.get('q')! } : {}) })
          }
        />
        <Input.Search
          className={styles.search}
          aria-label={copy.r2_catalog_search}
          placeholder={copy.r3_main_catalog_search}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onSearch={(q) => filter(q, kind)}
        />
        <Select
          aria-label={copy.r2_catalog_all}
          value={kind}
          onChange={(value) =>
            change({ kind: value, record_type: '', rule_type: '', skill_type: '', basis: '', authority: '' })
          }
          options={[
            { value: '', label: copy.r2_catalog_all },
            ...pillarKinds[pillar].map((value) => ({ value, label: terms.kinds[value] })),
          ]}
        />
        <div className={styles['catalog-refine']}>
          <CatalogFilters
            params={params}
            facets={query.data?.data.facets ?? {}}
            change={change}
            canReadDrafts={identity.canRead}
          >
            {identity.canRead && (
              <div className={styles.actions}>
                <Link to="/ontology/catalog?pillar=event&kind=issue&record_type=analysis_run">
                  {copy.r4bl_historical_analysis}
                </Link>
                {identity.canEdit && (kind === 'data' || kind === 'rule' || kind === 'skill') && (
                  <Suspense fallback={null}>
                    <LegacyBlock page={false}>
                      <ImportControl kind={kind} onImported={query.reload} />
                    </LegacyBlock>
                  </Suspense>
                )}
              </div>
            )}
          </CatalogFilters>
        </div>
      </div>
      {!query.data ? (
        <ResourceState error={query.error} reload={query.reload} />
      ) : !query.data.data.items.length ? (
        <StateBlock
          state="empty"
          description={copy.r3_main_catalog_none}
          action={{
            label: copy.r3_main_catalog_clear,
            onClick: () => {
              setText('');
              setParams({});
            },
          }}
        />
      ) : (
        <DataTable<Item>
          rowKey="id"
          columns={columns}
          viewMode={professional ? 'professional' : 'simple'}
          dataSource={query.data.data.items}
          emptyAction={{
            label: copy.r3_main_catalog_clear,
            onClick: () => {
              setText('');
              setParams({});
            },
          }}
          tableProps={{
            className: styles['catalog-table'],
            tableLayout: 'fixed',
            onRow: (_, index) =>
              ({
                'data-testid': index === 0 ? 'table-first-row' : undefined,
              }) as React.HTMLAttributes<HTMLElement>,
          }}
          pagination={{
            current: page,
            total: query.data.data.total,
            pageSize: 25,
            showSizeChanger: false,
            onChange: (value) => filter(params.get('q') || '', kind, value),
          }}
        />
      )}
    </PageLayout>
  );
}
