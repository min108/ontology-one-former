import { Alert, Button, Input, Modal, Pagination, Radio, Select } from 'antd';
import { lazy, Suspense, useState } from 'react';
import { useSessionStore } from '../../state/session';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { invokeCapability } from '../../api/client';
import type { ElementListResult, ShelfChange, ShelfDetail, ShelfList } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { FoldRow, LegacyBlock, PageHeader, PageLayout, StatusTag } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';

const Visibility = lazy(() => import('@legacy/components/EntityVisibility'));
const copy = terms.labels,
  base = '/ontology/collections';
const views = {
  topic: copy.r4bl_topic,
  project: copy.r4bl_project,
  experience: copy.r4bl_experience,
  all: copy.r12_asset_knowledge_all,
};
const states = { published: copy.r4bl_published, working: copy.r4bl_working, all: copy.r4bl_all };
const href = (id: string) => base + '/' + encodeURIComponent(id);
export default function CollectionsPage() {
  const identity = useBuildIdentity(),
    { id = '' } = useParams();
  return <Shelf key={identity.key + id} id={id} />;
}
export function CollectionLibrary() {
  return <Shelf id="" embedded />;
}
function Shelf({ id, embedded = false }: { id: string; embedded?: boolean }) {
  const [params, setParams] = useSearchParams(),
    navigate = useNavigate(),
    life = useLifetime(),
    identity = useBuildIdentity();
  const tenant = useSessionStore((s) => s.session?.workspace.tenant_id);
  const view = (params.get('knowledge_view') ?? params.get('view')) as keyof typeof views,
    state = params.get('state') as keyof typeof states;
  const selectedView = Object.hasOwn(views, view) ? view : 'topic',
    selectedState = Object.hasOwn(states, state) ? state : 'published';
  const page = Math.max(1, Number(params.get('page')) || 1),
    article = params.get('article') ?? '';
  const [q, setQ] = useState(params.get('q') ?? ''),
    [mode, setMode] = useState<'create' | 'add' | 'remove'>();
  const [title, setTitle] = useState(''),
    [note, setNote] = useState(''),
    [subject, setSubject] = useState(''),
    [search, setSearch] = useState(''),
    [collectionType, setCollectionType] = useState<'topic' | 'project'>('topic');
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [message, setMessage] = useState('');
  const index = useResource<ShelfList>(
    '/v2/knowledge/collections?' +
      new URLSearchParams({
        view: selectedView,
        q: params.get('q') ?? '',
        status: params.get('status') ?? '',
        page: String(page),
      }),
    !id,
  );
  const detail = useResource<ShelfDetail>(
    '/v2/knowledge/collections/' +
      encodeURIComponent(id) +
      '?' +
      new URLSearchParams({ state: selectedState, article_id: article, page: String(page) }),
    Boolean(id),
  );
  const options = useResource<ElementListResult>(
    '/v2/elements?' +
      new URLSearchParams({
        pillar: 'all',
        kind: mode === 'create' ? 'project' : 'knowledge',
        q: search,
        page_size: '40',
      }),
    mode === 'add' || (mode === 'create' && collectionType === 'project'),
  );
  function update(values: Record<string, string>) {
    const next = new URLSearchParams(params);
    next.delete('page');
    for (const [k, v] of Object.entries(values)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next);
  }
  function open(action: typeof mode, asset = '') {
    setMode(action);
    setError('');
    setSubject(asset);
    setSearch('');
    setTitle('');
    setNote('');
    setCollectionType(selectedView === 'project' ? 'project' : 'topic');
  }
  async function save() {
    const signal = life.current?.signal;
    if (!mode || busy || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      const result = await invokeCapability<ShelfChange>(
        mode === 'create' ? 'collection.create' : 'collection.manage_member',
        mode === 'create'
          ? {
              scope: collectionType,
              title: title.trim(),
              intro: note.trim(),
              project_id: collectionType === 'project' ? subject : '',
            }
          : { collection_id: id, asset_id: subject, action: mode, reason: note.trim() },
        { signal },
      );
      if (signal?.aborted) return;
      setMode(undefined);
      setMessage(mode === 'create' ? copy.r4bl_saved_collection : copy.r4bl_saved_member);
      if (mode === 'create') navigate(href(result.collection_id));
      else {
        update({ state: 'all', article: '' });
        detail.reload();
      }
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  const shelf = detail.data;
  const pages = (total: number, size: number) => (
    <Pagination
      current={page}
      total={total}
      pageSize={size}
      hideOnSinglePage
      showSizeChanger={false}
      onChange={(n) => update({ page: String(n) })}
    />
  );
  const chooser = (
    <Select
      aria-label={mode === 'create' ? copy.r4bl_collection_project : copy.r4bl_article}
      placeholder={copy.r4bl_select}
      value={subject || undefined}
      showSearch={{ onSearch: setSearch, filterOption: false }}
      onChange={setSubject}
      options={options.data?.data.items.map((e) => ({ value: e.id, label: e.title })) ?? []}
      loading={options.refreshing}
    />
  );
  const header = (
    <PageHeader
      title={id ? (shelf?.collection.title ?? copy.r4bl_collections) : copy.r4bl_collections}
      back={id ? { label: copy.r4bl_collections, href: base } : undefined}
      primaryAction={
        identity.canEdit
          ? {
              label: id ? copy.r4bl_member_add : copy.r4bl_collection_new,
              onClick: () => open(id ? 'add' : 'create'),
            }
          : undefined
      }
    />
  );
  const contents = (
    <>
      <div className={styles.stack}>
        {message && <Alert type="success" role="status" title={message} />}
        {!id ? (
          <>
            <div className={styles.actions}>
              <Radio.Group
                aria-label={copy.r4bl_collections}
                value={selectedView}
                onChange={(e) => update({ view: e.target.value, knowledge_view: '' })}
                options={Object.entries(views).map(([value, label]) => ({ value, label }))}
              />
              <Select
                aria-label={copy.r4bl_status}
                value={params.get('status') || ''}
                options={[
                  '',
                  ...(identity.canRead
                    ? ['draft', 'review', 'approved', 'published', 'returned', 'archived']
                    : ['published']),
                ].map((value) => ({
                  value,
                  label: value ? (terms.statuses.element as Record<string, string>)[value] : copy.r4bl_all,
                }))}
                onChange={(value) => update({ status: value })}
              />
              <Input.Search
                allowClear
                aria-label={copy.r4bl_collections}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onSearch={(value) => update({ q: value.trim() })}
              />
            </div>
            {!index.data || index.error ? (
              <ResourceState error={index.error} reload={index.reload} />
            ) : (
              <section className={styles.card}>
                <h2>{views[selectedView]}</h2>
                {index.data.items.length ? (
                  <ul>
                    {index.data.items.map((row) => (
                      <li key={row.id}>
                        <Link
                          to={
                            selectedView === 'experience' || selectedView === 'all'
                              ? '/ontology/elements/' + encodeURIComponent(row.id)
                              : href(row.id)
                          }
                        >
                          {row.title}
                        </Link>
                        {row.summary && <p>{row.summary}</p>}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>{copy.r4bl_no_collections}</p>
                )}
                {pages(index.data.total, index.data.page_size)}
              </section>
            )}
          </>
        ) : !shelf || detail.error ? (
          <ResourceState error={detail.error} reload={detail.reload} />
        ) : (
          <>
            <section className={styles.card}>
              <h2>{copy.r4bl_intro}</h2>
              <p className={styles.paragraph}>{shelf.intro || copy.r4bl_not_recorded}</p>
              <p>
                {copy.r4bl_sharing} ·{' '}
                {shelf.sharing === 'headquarters' ? copy.r4bl_headquarters : copy.r4bl_own_institution}
              </p>
            </section>
            {tenant && (
              <FoldRow
                title={copy.r4bl_sharing}
                summary={
                  shelf.sharing === 'headquarters' ? copy.r4bl_headquarters : copy.r4bl_own_institution
                }
              >
                <Suspense>
                  <LegacyBlock page={false}>
                    <Visibility
                      entityId={id}
                      tenantId={tenant}
                      canEdit={identity.canEdit}
                      onUpdated={detail.reload}
                    />
                  </LegacyBlock>
                </Suspense>
              </FoldRow>
            )}
            <section className={styles.card}>
              <h2>{copy.r4bl_contents}</h2>
              <Radio.Group
                aria-label={copy.r4bl_status}
                value={selectedState}
                onChange={(e) => update({ state: e.target.value, article: '' })}
                options={Object.entries(states)
                  .filter(([k]) => identity.canRead || k === 'published')
                  .map(([value, label]) => ({
                    value,
                    label: label + ' (' + (shelf.counts[value] ?? 0) + ')',
                  }))}
              />
              {shelf.items.length ? (
                <ol>
                  {shelf.items.map((row) => (
                    <li key={row.id}>
                      <Button type="link" onClick={() => update({ article: row.id })}>
                        {row.title}
                      </Button>{' '}
                      <StatusTag status={row.status} />
                      <p>
                        {copy.r4bl_membership_version} {row.version}
                        {row.reason ? ' · ' + row.reason : ''}
                      </p>
                      {identity.canEdit && (
                        <Button type="text" onClick={() => open('remove', row.id)}>
                          {copy.r4bl_member_remove}
                        </Button>
                      )}
                    </li>
                  ))}
                </ol>
              ) : (
                <p>{copy.r4bl_no_articles}</p>
              )}
              {pages(shelf.total, shelf.page_size)}
            </section>
            {Boolean(shelf.source_projects?.length) && (
              <section className={styles.card}>
                <h2>{copy.r12_asset_project}</h2>
                {shelf.source_projects?.map((p) => (
                  <Link key={p.id} to={'/projects/' + encodeURIComponent(p.id)}>
                    {p.title}
                  </Link>
                ))}
              </section>
            )}
            {shelf.reading && (
              <article className={styles.card}>
                <h2>{shelf.reading.title}</h2>
                <p>
                  {copy.r4bl_membership_version} {shelf.reading.version}
                </p>
                {shelf.reading.chapters.length > 0 && (
                  <nav aria-label={copy.r12_asset_chapters}>
                    <ol>
                      {shelf.reading.chapters.map((chapter, i) => (
                        <li key={i}>
                          <a href={'#chapter-' + (i + 1)}>{chapter.title}</a>
                        </li>
                      ))}
                    </ol>
                  </nav>
                )}
                {shelf.reading.chapters.length ? (
                  shelf.reading.chapters.map((c, i) => (
                    <section key={i} id={'chapter-' + (i + 1)}>
                      <h3>{c.title}</h3>
                      <p className={styles.paragraph}>{c.content}</p>
                    </section>
                  ))
                ) : (
                  <p className={styles.paragraph}>{shelf.reading.content || shelf.reading.summary}</p>
                )}
                <Link
                  to={
                    '/ontology/elements/' +
                    encodeURIComponent(shelf.reading.id) +
                    '?version=' +
                    shelf.reading.version +
                    '&collection=' +
                    encodeURIComponent(id)
                  }
                >
                  {copy.r4bl_view_source_record}
                </Link>
              </article>
            )}
          </>
        )}
      </div>
      <Modal
        open={Boolean(mode)}
        title={
          mode === 'create'
            ? copy.r4bl_collection_new
            : mode === 'add'
              ? copy.r4bl_member_add
              : copy.r4bl_member_remove
        }
        onOk={() => void save()}
        onCancel={() => !busy && setMode(undefined)}
        confirmLoading={busy}
        okText={copy.r4bl_confirm}
        cancelText={copy.r4bl_cancel}
        okButtonProps={{
          disabled:
            mode === 'create'
              ? !title.trim() || (collectionType === 'project' && !subject)
              : !subject || !note.trim(),
        }}
      >
        {error && <Alert role="alert" type="error" title={error} />}
        {mode === 'create' && (
          <>
            <Radio.Group
              value={collectionType}
              onChange={(e) => {
                setCollectionType(e.target.value);
                setSubject('');
              }}
              options={['topic', 'project'].map((k) => ({
                value: k,
                label: views[k as 'topic' | 'project'],
              }))}
            />
            <label className={styles.field}>
              {copy.r4bl_collection_name}
              <Input value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)} />
            </label>
          </>
        )}
        {(mode === 'add' || (mode === 'create' && collectionType === 'project')) && (
          <div className={styles.field}>
            {mode === 'create' ? copy.r4bl_collection_project : copy.r4bl_article}
            {chooser}
          </div>
        )}
        <label className={styles.field}>
          {mode === 'create' ? copy.r4bl_intro : copy.r4bl_membership_reason}
          <Input.TextArea
            value={note}
            maxLength={mode === 'create' ? 5000 : 500}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
      </Modal>
    </>
  );
  if (embedded)
    return (
      <section className={styles.stack}>
        <div className={styles.actions}>
          <h2>{copy.r4bl_collections}</h2>
          {identity.canEdit && <Button onClick={() => open('create')}>{copy.r4bl_collection_new}</Button>}
        </div>
        {contents}
      </section>
    );
  return (
    <PageLayout variant="archive" header={header}>
      {contents}
    </PageLayout>
  );
}
