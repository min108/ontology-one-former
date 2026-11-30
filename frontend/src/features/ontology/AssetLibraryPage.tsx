import { Button, Checkbox, Input, Pagination, Radio, Select, Tree } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { PageHeader, PageLayout, StatusTag, FoldRow } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity } from '../build/shared';
import styles from '../build/Build.module.css';
import { inactiveAsset, type RecordData } from './assetRecord';
import { elementHref } from './elementHref';
import { ManualAssetCreate } from './ManualAssetCreate';
import { AssetImportControl } from './AssetImportControl';
import { CollectionLibrary } from './CollectionsPage';

const c = terms.labels;
const categories = {
  data: c.r12_asset_data,
  rule: c.r12_asset_rule,
  skill: c.r12_asset_skill,
  knowledge: c.r12_asset_knowledge,
};
const branches = ['domain', 'category', 'subcategory', 'authority', 'basis', 'version_key'];
const facets = {
  status: c.r4bl_status,
  source_kind: c.r12_asset_method,
  asset_source: c.r12_asset_source,
  rule_type: c.r12_asset_ruletype,
  skill_type: c.r12_asset_skilltype,
  ownership: c.r12_asset_owner,
};
type TreeEntry = { key: string; title: string; children: TreeEntry[] };
type Branch = { id: string; label: string; path: Record<string, string>; count: number; children: Branch[] };
type Item = {
  id: string;
  title: string;
  summary: string;
  status: string;
  kind: string;
  domain: string;
  payload: RecordData['payload'];
};
type Results = {
  total: number;
  items: Item[];
  historical_total: number;
  facets: Record<string, Record<string, number>>;
};
type Instances = { records: number; units: number; datasets: number };
const flatten = (nodes: Branch[]): Branch[] => nodes.flatMap((node) => [node, ...flatten(node.children)]);
const treeData = (nodes: Branch[]): TreeEntry[] =>
  nodes.map((n) => ({ key: n.id, title: n.label + ' (' + n.count + ')', children: treeData(n.children) }));
export default function AssetLibraryPage() {
  const identity = useBuildIdentity();
  return <Library key={identity.key} />;
}
function Library() {
  const [params, setParams] = useSearchParams();
  const key = params.get('kind') as keyof typeof categories;
  const kind = Object.hasOwn(categories, key) ? key : 'data';
  const selectedQ = params.get('q') || '';
  const [q, setQ] = useState(selectedQ);
  const [lastQ, setLastQ] = useState(selectedQ);
  if (selectedQ !== lastQ) {
    setQ(selectedQ);
    setLastQ(selectedQ);
  }
  const page = Math.max(1, Math.floor(Number(params.get('page')) || 1));
  const query = new URLSearchParams();
  for (const name of [...branches, ...Object.keys(facets), 'view', 'history', 'q']) {
    const value = params.get(name);
    if (value) query.set(name, value);
  }
  query.set('kind', kind);
  const treeQuery = new URLSearchParams(query);
  branches.forEach((name) => treeQuery.delete(name));
  query.set('page', String(page));
  query.set('page_size', '20');
  const tree = useResource<{ nodes: Branch[]; total: number }>(
    '/asset-catalog/tree?' + treeQuery,
    kind !== 'knowledge',
  );
  const result = useResource<Results>('/asset-catalog/items?' + query, kind !== 'knowledge');
  const catalog = useResource<{ kinds: { kind: string; count: number }[] }>('/catalog');
  const instances = useResource<{ summary: Instances; by_standard: Record<string, Instances> }>(
    '/data-instances/summary',
    kind === 'data',
  );
  const nodes = tree.data?.nodes ?? [],
    allNodes = flatten(nodes);
  const selected = allNodes
    .filter((n) => Object.entries(n.path).every(([k, v]) => params.get(k) === v))
    .at(-1);
  const groups = selected ? selected.children : nodes;
  const show =
    !!selected ||
    params.get('display') === 'all' ||
    Object.keys(facets).some((k) => params.has(k)) ||
    !!selectedQ ||
    params.has('history');
  function update(values: Record<string, string>, resetBranch = false) {
    const next = new URLSearchParams(params);
    next.delete('page');
    if (resetBranch) branches.forEach((k) => next.delete(k));
    for (const [k, v] of Object.entries(values)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next);
  }
  const choose = (n?: Branch) => update(n?.path ?? {}, true);
  const relevant = Object.keys(facets).filter(
    (k) =>
      ['status', 'source_kind'].includes(k) ||
      (kind === 'rule' && ['rule_type', 'asset_source'].includes(k)) ||
      (kind === 'skill' && k === 'skill_type') ||
      (kind === 'data' && k === 'ownership'),
  );
  function refreshed() {
    catalog.reload();
    tree.reload();
    instances.reload();
    result.reload();
    update({ display: 'all' });
  }
  function label(field: string, value: string) {
    if (value === '__empty__') return c.r12_asset_unmarked;
    if (field === 'status') return (terms.statuses.element as Record<string, string>)[value] ?? value;
    if (field === 'source_kind')
      return (
        (
          {
            imported: c.r4bl_imported,
            regulation: c.r4bl_regulation,
            demo: c.r4bl_demo,
            user: c.r4bl_user,
          } as Record<string, string>
        )[value] ?? value
      );
    return value;
  }
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={c.r12_asset_library}
          back={{ label: c.r2_catalog_title, href: '/ontology/catalog' }}
          extra={
            <div className={styles.actions}>
              <ManualAssetCreate key={kind} kind={kind} />
              {kind !== 'knowledge' && <AssetImportControl kind={kind} onImported={refreshed} />}
              {kind === 'skill' && <Link to="/build/skills">{c.r12_asset_skill_desk}</Link>}
              <Link to="/ontology/graph">{c.r12_asset_graph}</Link>
            </div>
          }
        />
      }
    >
      <div className={styles.stack}>
        <Radio.Group
          role="radiogroup"
          aria-label={c.r12_asset_classes}
          value={kind}
          onChange={(e) => setParams({ kind: e.target.value })}
          options={Object.entries(categories).map(([value, name]) => {
            const n = catalog.data?.kinds.find((k) => k.kind === value);
            return { value, label: name + (n ? ' (' + n.count + ')' : '') };
          })}
        />
        {kind === 'knowledge' ? (
          <CollectionLibrary />
        ) : (
          <>
            <section className={styles.card}>
              <div className={styles.actions}>
                <Input.Search
                  className={styles.search}
                  aria-label={c.r12_asset_search}
                  placeholder={c.r2_catalog_search}
                  allowClear
                  value={q}
                  onChange={(e) => {
                    setQ(e.target.value);
                    if (!e.target.value) update({ q: '' });
                  }}
                  onSearch={(v) => update({ q: v.trim() })}
                />
                {kind === 'rule' && (
                  <Radio.Group
                    aria-label={c.r12_asset_branch}
                    value={params.get('view') || 'business'}
                    options={[
                      { value: 'business', label: c.r12_asset_business },
                      { value: 'source', label: c.r12_asset_law },
                    ]}
                    onChange={(e) => update({ view: e.target.value }, true)}
                  />
                )}
              </div>
              <FoldRow title={c.r12_asset_branch} summary={selected?.label || categories[kind]}>
                {!tree.data || tree.error ? (
                  <ResourceState error={tree.error} reload={tree.reload} />
                ) : (
                  <>
                    <Tree
                      treeData={treeData(nodes)}
                      selectedKeys={selected ? [selected.id] : []}
                      onSelect={(keys) => choose(allNodes.find((n) => n.id === keys[0]))}
                    />
                    <Button disabled={!selected} onClick={() => choose()}>
                      {c.r12_asset_clear}
                    </Button>
                  </>
                )}
              </FoldRow>
              <div className={styles.actions}>
                {relevant.map((k) => (
                  <label key={k} className={styles.field}>
                    {k === 'source_kind' && kind !== 'rule'
                      ? c.r12_asset_source
                      : facets[k as keyof typeof facets]}
                    <Select
                      aria-label={
                        k === 'source_kind' && kind !== 'rule'
                          ? c.r12_asset_source
                          : facets[k as keyof typeof facets]
                      }
                      value={params.get(k) || ''}
                      onChange={(v) => update({ [k]: v })}
                      options={[
                        { value: '', label: c.r4bl_all },
                        ...Object.entries(result.data?.facets[k] ?? {}).map(([v, n]) => ({
                          value: v,
                          label: label(k, v) + ' (' + n + ')',
                        })),
                      ]}
                    />
                  </label>
                ))}
              </div>
              {groups.length > 0 && (
                <div className={styles.actions}>
                  {groups.map((n) => (
                    <Button key={n.id} onClick={() => choose(n)}>
                      {n.label} ({n.count})
                    </Button>
                  ))}
                </div>
              )}
            </section>
            {kind === 'data' && instances.data && (
              <FoldRow
                title={c.r12_asset_summary}
                summary={c.r12_asset_rows + ' ' + instances.data.summary.records}
              >
                <p>
                  {c.r12_asset_units} {instances.data.summary.units} · {c.r12_asset_ledgers}{' '}
                  {instances.data.summary.datasets}
                </p>
                <Link to="/datasets">{c.r12_asset_original}</Link>
              </FoldRow>
            )}
            {!result.data || result.error ? (
              <ResourceState error={result.error} reload={result.reload} />
            ) : (
              <>
                {!show ? (
                  <Button onClick={() => update({ display: 'all' })}>
                    {c.r12_asset_select_all} ({result.data.total})
                  </Button>
                ) : (
                  <section className={styles.card}>
                    <h2>
                      {selected?.label || categories[kind]} ({result.data.total})
                    </h2>
                    {!result.data.items.length && <p>{c.r3_main_catalog_none}</p>}
                    {result.data.items.map((r) => (
                      <article key={r.id}>
                        <h3>
                          <Link
                            to={
                              inactiveAsset(r.payload)
                                ? '/assets/' + encodeURIComponent(r.id)
                                : elementHref(r.id, r.kind)
                            }
                          >
                            {r.title}
                          </Link>
                        </h3>
                        <StatusTag status={r.status} /> {r.domain}
                        <p>{r.summary}</p>
                        {kind === 'data' && instances.data?.by_standard[r.id] && (
                          <Link to={elementHref(r.id, r.kind) + '#data-instances'}>
                            {c.r12_asset_rows} {instances.data.by_standard[r.id].records}
                          </Link>
                        )}
                      </article>
                    ))}
                    <Pagination
                      current={page}
                      total={result.data.total}
                      pageSize={20}
                      hideOnSinglePage
                      showSizeChanger={false}
                      onChange={(v) => update({ page: String(v) })}
                    />
                  </section>
                )}
                {(result.data.historical_total > 0 || params.get('history') === 'all') && (
                  <Checkbox
                    checked={params.get('history') === 'all'}
                    onChange={(e) => update({ history: e.target.checked ? 'all' : '', display: 'all' })}
                  >
                    {params.get('history') === 'all' ? c.r12_asset_current : c.r12_asset_with_history} (
                    {result.data.historical_total})
                  </Checkbox>
                )}
              </>
            )}
          </>
        )}
      </div>
    </PageLayout>
  );
}
