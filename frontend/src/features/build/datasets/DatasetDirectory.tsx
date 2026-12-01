import { Input, Pagination } from 'antd';
import { Database, FileSpreadsheet } from 'lucide-react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState, useResource } from '../../admin/shared';
import { useBuildIdentity } from '../shared';
import { parentLink, statuses, type IntakeContext } from '../materials/model';
import styles from '../Build.module.css';
import presentation from './DatasetDirectory.module.css';
import DatasetIntake from './DatasetIntake';
import { c, formatted, type Directory } from './model';

export default function DatasetDirectory() {
  const { key, canEdit } = useBuildIdentity();
  return <LedgerList key={key} canEdit={canEdit} />;
}
function LedgerList({ canEdit }: { canEdit: boolean }) {
  const [params, setParams] = useSearchParams(),
    navigate = useNavigate();
  const q = params.get('q') || '',
    org = params.get('org') || '',
    requested = Number(params.get('page'));
  const page = Number.isSafeInteger(requested) && requested > 0 ? requested : 1;
  const context: IntakeContext = {
    project_id: params.get('project_id') || '',
    task_id: params.get('task_id') || '',
    matter_id: params.get('matter_id') || '',
  };
  const back = parentLink(context);
  const list = useResource<Directory>(
    '/datasets?' + new URLSearchParams({ q, org_id: org, page: String(page), page_size: '20', ...context }),
  );
  function change(key: string, value: string) {
    if (window.location.pathname !== '/datasets') return;
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value) next.set(key, value);
        else next.delete(key);
        if (key === 'q' || key === 'org') next.delete('page');
        return next;
      },
      { replace: true },
    );
  }
  const data = list.data,
    organizations = new Map(data?.organizations.map((item) => [item.org_id, item.title]) || []);
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={c.title}
          back={back}
          primaryAction={canEdit ? { label: c.import, onClick: () => change('upload', '1') } : undefined}
        />
      }
    >
      {back && <Link to="/datasets">{c.all}</Link>}
      <div className={presentation.entries} data-ledger-entries>
        <button
          type="button"
          disabled={!canEdit}
          className={presentation.entry}
          data-ledger-entry
          onClick={() => change('upload', '1')}
        >
          <FileSpreadsheet aria-hidden />
          <strong>{c.fileMode}</strong>
          <span>{c.fileGuide}</span>
        </button>
        <Link to="/data-sources" className={presentation.entry} data-ledger-entry>
          <Database aria-hidden />
          <strong>{c.sourceMode}</strong>
          <span>{c.sourceGuide}</span>
        </Link>
      </div>
      <div className={styles.toolbar}>
        <Input.Search
          className={styles.search}
          aria-label={c.search}
          placeholder={c.search}
          allowClear
          value={q}
          onChange={(e) => change('q', e.target.value)}
        />
        <label className={styles.field}>
          {c.filterOrg}
          <select aria-label={c.filterOrg} value={org} onChange={(e) => change('org', e.target.value)}>
            <option value="">{c.allOrgs}</option>
            {data?.organizations.map((item) => (
              <option key={item.org_id} value={item.org_id}>
                {item.title} ({formatted(item.count)})
              </option>
            ))}
          </select>
        </label>
      </div>
      {!data || list.error ? (
        <ResourceState error={list.error} reload={list.reload} />
      ) : (
        <>
          <h2>
            {c.catalog} · {formatted(data.total)}
          </h2>
          <p>
            {formatted(data.stats.datasets)} {c.datasetCount} · {formatted(data.stats.rows)} {c.rowCount} ·{' '}
            {formatted(data.stats.organizations)} {c.orgCount} · {formatted(data.stats.confirmed_mappings)}{' '}
            {c.mappingCount}
          </p>
          {!data.items.length && <p>{c.empty}</p>}
          {data.items.map((row) => (
            <article className={styles.card} key={row.id}>
              <h3>
                <Link to={'/datasets/' + encodeURIComponent(row.id)}>{row.title}</Link>
              </h3>
              <p>
                {row.domain} · {row.payload.grain || c.grainMissing} ·{' '}
                {organizations.get(row.org_id) || row.org_id} · {row.source_kind === 'demo' ? c.demo : c.user}
              </p>
              <p>
                {formatted(row.payload.row_count)} {c.rows} ·{' '}
                {formatted(row.payload.sheet_names?.length || 1)} {c.sheets} · {c.batch}{' '}
                {row.payload.batch_number || 1}
              </p>
              <p>
                {statuses[row.status] || row.status} ·{' '}
                {row.payload.analysis_readiness === 'ready'
                  ? c.ready
                  : row.payload.analysis_readiness === 'limited'
                    ? c.limited
                    : c.notReady}
                {row.updated_at &&
                  ' · ' + new Date(row.updated_at).toLocaleDateString('zh-CN') + ' ' + c.updated}
              </p>
            </article>
          ))}
          {(data.total > 20 || page > 1) && (
            <Pagination
              current={page}
              total={data.total}
              pageSize={20}
              showSizeChanger={false}
              onChange={(next) => change('page', String(next))}
            />
          )}
        </>
      )}
      <details className={styles.card}>
        <summary>{c.guide}</summary>
        <ol>
          {Object.values(c.steps).map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <div className={styles.actions}>
          <Link to="/assets?kind=data">{c.dictionary}</Link>
          <Link to="/applications">{c.example}</Link>
        </div>
      </details>
      {canEdit && (
        <DatasetIntake
          open={params.get('upload') === '1'}
          key={JSON.stringify(context)}
          context={context}
          onClose={() => change('upload', '')}
          onSaved={list.reload}
          onUploaded={(first, all) => {
            if (all.length === 1) void navigate('/datasets/' + encodeURIComponent(first.id));
            else change('upload', '');
          }}
        />
      )}
    </PageLayout>
  );
}
