import { Input, Pagination, Select } from 'antd';
import { Link, useSearchParams } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState, useResource } from '../../admin/shared';
import { useBuildIdentity } from '../shared';
import styles from '../Build.module.css';
import MaterialIntake from './MaterialIntake';
import {
  c,
  parentLink,
  sources,
  statuses,
  type IntakeContext,
  type LibraryResult,
  type Organization,
} from './model';

function facetOptions(counts: Record<string, number>, names: Record<string, string>, all: string) {
  const count = (value: string) => counts[value] ?? 0;
  return [
    { value: '', label: all + ' (' + Object.values(counts).reduce((a, b) => a + b, 0) + ')' },
    ...Array.from(new Set([...Object.keys(names), ...Object.keys(counts)]))
      .filter((key) => !['running', 'failed'].includes(key) || count(key))
      .map((value) => ({ value, label: (names[value] || value) + ' (' + count(value) + ')' })),
  ];
}
export default function MaterialDirectory() {
  const { key, canEdit } = useBuildIdentity();
  return <Directory key={key} canEdit={canEdit} />;
}
function Directory({ canEdit }: { canEdit: boolean }) {
  const [params, setParams] = useSearchParams();
  const q = params.get('q') || '',
    status = params.get('status') || '',
    source = params.get('source_kind') || '';
  const requestedPage = Number(params.get('page'));
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
  const context: IntakeContext = {
    project_id: params.get('project_id') || '',
    task_id: params.get('task_id') || '',
    matter_id: params.get('matter_id') || '',
  };
  const back = parentLink(context);
  const path =
    '/materials?' +
    new URLSearchParams({ q, status, source_kind: source, ...context, page: String(page), page_size: '24' });
  const library = useResource<LibraryResult>(path);
  const organizations = useResource<{ items: Organization[] }>('/entities?kind=organization&page_size=100');
  const rows = library.data?.items || [],
    orgs = organizations.data?.items || [];
  const orgNames = new Map(orgs.map((row) => [row.id, row.title]));
  function change(key: string, value: string) {
    if (window.location.pathname !== '/materials') return;
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value) next.set(key, value);
        else next.delete(key);
        if (['q', 'status', 'source_kind'].includes(key)) next.delete('page');
        return next;
      },
      { replace: true },
    );
  }
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={c.title}
          back={back}
          primaryAction={canEdit ? { label: c.batch, onClick: () => change('upload', '1') } : undefined}
          extra={<Link to="/datasets">{c.ledger}</Link>}
        />
      }
    >
      {back && <Link to="/materials">{c.all}</Link>}
      <div className={styles.toolbar}>
        <Input.Search
          className={styles.search}
          aria-label={c.search}
          placeholder={c.search}
          allowClear
          value={q}
          onChange={(e) => change('q', e.target.value)}
        />
        <Select
          aria-label={c.status}
          value={status}
          options={facetOptions(library.data?.facets.status ?? {}, statuses, c.allStatuses)}
          onChange={(v) => change('status', v)}
        />
        <Select
          aria-label={c.source}
          value={source}
          options={facetOptions(library.data?.facets.source_kind ?? {}, sources, c.allSources)}
          onChange={(v) => change('source_kind', v)}
        />
      </div>
      {!library.data || library.error ? (
        <ResourceState error={library.error} reload={library.reload} />
      ) : (
        <>
          <h2>{c.catalog}</h2>
          <p>
            {c.result} {library.data.total} · {c.chunks}{' '}
            {rows.reduce((sum, row) => sum + row.payload.chunk_count, 0)} · {c.candidates}{' '}
            {rows.reduce((sum, row) => sum + row.payload.candidate_count, 0)} · {c.unsegmented}{' '}
            {rows.filter((row) => row.payload.segmentation_status === 'unsegmented').length}
          </p>
          {!rows.length && <p>{c.empty}</p>}
          {rows.map((row) => (
            <article key={row.id} className={styles.card}>
              <h3>
                <Link to={'/materials/' + encodeURIComponent(row.id)}>{row.title}</Link>
              </h3>
              <p>
                {row.payload.format} · {sources[row.source_kind] || row.source_kind} ·{' '}
                {statuses[row.status] || row.status}
              </p>
              {row.summary && <p>{row.summary}</p>}
              <p>
                {row.domain || c.defaultDomain} · {orgNames.get(row.org_id) || row.org_id || c.unknownOrg}
                {row.updated_at &&
                  ' · ' + new Date(row.updated_at).toLocaleDateString('zh-CN') + ' ' + c.updated}
              </p>
              <p>
                {row.payload.segmentation_status === 'unsegmented'
                  ? c.waiting
                  : row.payload.candidate_count +
                    ' ' +
                    c.candidate +
                    ' · ' +
                    row.payload.chunk_count +
                    ' ' +
                    c.chunk}
              </p>
            </article>
          ))}
          {(library.data.total > 24 || page > 1) && (
            <Pagination
              current={page}
              pageSize={24}
              total={library.data.total}
              showSizeChanger={false}
              onChange={(p) => change('page', String(p))}
            />
          )}
        </>
      )}
      {organizations.error && <ResourceState error={organizations.error} reload={organizations.reload} />}
      {canEdit && (
        <MaterialIntake
          key={JSON.stringify(context)}
          open={params.get('upload') === '1'}
          setOpen={(open) => change('upload', open ? '1' : '')}
          context={context}
          organizations={orgs}
          onSaved={library.reload}
        />
      )}
    </PageLayout>
  );
}
