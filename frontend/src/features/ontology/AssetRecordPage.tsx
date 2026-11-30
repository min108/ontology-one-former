import { Button } from 'antd';
import { lazy, Suspense, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useSessionStore } from '../../state/session';
import { terms } from '../../i18n/zh-CN';
import { LegacyBlock, PageHeader, PageLayout, StatusTag } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity } from '../build/shared';
import { AssetSources } from './AssetSources';
import { readingFields } from './assetReading';
import styles from '../build/Build.module.css';
import { AssetWorkflow } from './AssetWorkflow';
import { AssetRecordEditor } from './AssetRecordEditor';
import { AssetHistory, AssetRelations } from './AssetRecordHistory';
import { CollectionMembership } from './CollectionMembership';
import { fieldText, inactiveAsset, type RecordData } from './assetRecord';
import { objectValue } from './DraftField';
const c = terms.labels;
const Visibility = lazy(() => import('@legacy/components/EntityVisibility'));
const Instances = lazy(async () => ({
  default: (await import('@legacy/components/DataInstances')).DataInstances,
}));
const Lineage = lazy(async () => ({
  default: (await import('@legacy/components/SourceLineage')).SourceLineage,
}));
const Placement = lazy(async () => ({
  default: (await import('@legacy/components/AssetPlacement')).AssetPlacement,
}));
const Authority = lazy(async () => ({
  default: (await import('@legacy/components/AuthorityRuleSummary')).AuthorityRuleSummary,
}));
const assetKinds = ['data', 'rule', 'skill', 'knowledge'];
export default function AssetRecordPage() {
  const { id = '' } = useParams(),
    identity = useBuildIdentity(),
    [params] = useSearchParams();
  return <RecordPage key={[identity.key, id, params.get('version') ?? ''].join('/')} id={id} />;
}
function RecordPage({ id }: { id: string }) {
  const [params, setParams] = useSearchParams(),
    identity = useBuildIdentity();
  const workspace = useSessionStore((s) => s.session?.workspace.tenant_id);
  const requested = params.get('version');
  const valid = requested === null || /^[1-9][0-9]{0,8}$/.test(requested);
  const path =
    '/entities/' + encodeURIComponent(id) + (requested ? '?version=' + encodeURIComponent(requested) : '');
  const record = useResource<RecordData>(path, valid);
  const [editing, setEditing] = useState(false),
    [place, setPlace] = useState(params.get('placement') === '1');
  const tabs = { detail: c.r12_asset_detail, relations: c.r12_asset_relations, history: c.r12_asset_history };
  const selected = params.get('tab') as keyof typeof tabs,
    tab = Object.hasOwn(tabs, selected) ? selected : 'detail';
  const r = record.data;
  const p = r?.payload ?? {};
  const historical = !!requested || inactiveAsset(p) || !!p.snapshot_readonly;
  const canEdit = identity.canEdit && !historical && !p.managed_skill;
  const primary = r && assetKinds.includes(r.kind);
  const title = r?.title ?? c.r12_asset_library;
  const encoded = encodeURIComponent(id),
    canonical = '/ontology/elements/' + encoded;
  function setTab(v: string) {
    const next = new URLSearchParams(params);
    next.set('tab', v);
    setParams(next);
  }
  function saved(open = false) {
    setEditing(false);
    record.reload();
    if (open) setPlace(true);
  }
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={title}
          back={{ label: c.r12_asset_library, href: '/assets' + (r && primary ? '?kind=' + r.kind : '') }}
          status={r && <StatusTag status={r.status} />}
          extra={
            r && (
              <div className={styles.actions}>
                {primary && !inactiveAsset(p) && <Link to={canonical}>{c.r4a1_legacy_details_link}</Link>}
                {canEdit &&
                  (p.authority_spec ? (
                    <Link to={'/authority/' + encoded}>{c.r12_asset_authority}</Link>
                  ) : (
                    <Button onClick={() => setEditing(true)}>{c.r12_asset_edit}</Button>
                  ))}
              </div>
            )
          }
        />
      }
    >
      {!valid ? (
        <p role="status">{c.r12_asset_unavailable}</p>
      ) : !r || record.error ? (
        <ResourceState error={record.error} reload={record.reload} />
      ) : (
        <div className={styles.stack}>
          {historical && (
            <div className={styles.card}>
              {c.r12_asset_previous} · v{r.version}{' '}
              {requested && <Link to={'/assets/' + encoded}>{c.r12_asset_live}</Link>}{' '}
              {typeof p.merged_into === 'string' && (
                <Link
                  to={
                    '/assets/' +
                    encodeURIComponent(p.merged_into) +
                    '#' +
                    encodeURIComponent(String(p.merged_section ?? ''))
                  }
                >
                  {c.r12_asset_merged}
                </Link>
              )}
            </div>
          )}
          <div className={styles.actions}>
            {!historical && <AssetWorkflow record={r} onSaved={() => saved()} />}
            {primary && canEdit && <Button onClick={() => setPlace(true)}>{c.r12_asset_location}</Button>}
            <Link to={'/graph?node=' + encoded + '&mode=focus'}>{c.r12_asset_graph}</Link>
            {primary && <Link to={'/impact?source=' + encoded}>{c.r12_asset_impact}</Link>}
            {r.org_id && r.org_id !== r.id && (
              <Link to={'/assets/' + encodeURIComponent(r.org_id)}>{c.r12_asset_organization}</Link>
            )}
            {r.kind === 'case' && <Link to={'/experience?case=' + encoded}>{c.r12_asset_experience}</Link>}
            {p.record_type === 'analysis_run' && (
              <Link to={'/apply/assistant?element=' + encoded}>{c.r12_asset_analysis}</Link>
            )}
            {r.kind === 'skill' && (
              <Link
                to={p.managed_skill ? '/build/skills/' + encoded : '/skill-development?legacy=' + encoded}
              >
                {p.managed_skill ? c.r12_asset_method_open : c.r12_asset_method_upgrade}
              </Link>
            )}
          </div>
          {workspace && !historical && (
            <Suspense>
              <LegacyBlock page={false}>
                <Visibility entityId={id} tenantId={workspace} canEdit={canEdit} />
              </LegacyBlock>
            </Suspense>
          )}
          <div className={styles.actions} role="group" aria-label={c.r12_asset_detail}>
            {Object.entries(tabs).map(([k, label]) => (
              <Button key={k} aria-pressed={tab === k} onClick={() => setTab(k)}>
                {label}
              </Button>
            ))}
          </div>
          {tab === 'history' ? (
            <AssetHistory record={r} onSaved={() => saved()} />
          ) : tab === 'relations' ? (
            <AssetRelations id={id} />
          ) : (
            <>
              <article className={styles.card}>
                <p className={styles.paragraph}>{r.summary}</p>
                <dl>
                  {readingFields(r).map(({ label, value }, i) => (
                    <div key={i}>
                      <dt>{label}</dt>
                      <dd className={styles.paragraph}>{fieldText(value)}</dd>
                    </div>
                  ))}
                </dl>
                {Array.isArray(p.article_sections) &&
                  p.article_sections.map((s, i) => {
                    const ch = objectValue(s);
                    return (
                      <section key={i} id={String(ch.id ?? 'chapter-' + (i + 1))}>
                        <h2>{fieldText(ch.title)}</h2>
                        <p className={styles.paragraph}>{fieldText(ch.content)}</p>
                      </section>
                    );
                  })}
              </article>
              {r.kind === 'knowledge' && !historical && <CollectionMembership assetId={id} />}
              {Boolean(p.authority_spec) && (
                <Suspense>
                  <LegacyBlock page={false}>
                    <Authority entity={r} />
                  </LegacyBlock>
                </Suspense>
              )}
              {p.record_type === 'analysis_run' && Array.isArray(p.findings) && (
                <section className={styles.card}>
                  <h2>{c.r12_edit_issue_findings}</h2>
                  {p.findings.map((entry, i) => {
                    const finding = objectValue(entry);
                    return (
                      <article key={i}>
                        <h3>{fieldText(finding.title) || String(i + 1)}</h3>
                        <p>{fieldText(finding.explanation || finding.description || finding.reason)}</p>
                        {typeof p.dataset_id === 'string' &&
                          Array.isArray(finding.row_numbers) &&
                          finding.row_numbers.map((row, n) => (
                            <Link
                              key={n}
                              to={
                                '/datasets/' +
                                encodeURIComponent(String(p.dataset_id)) +
                                '?row=' +
                                encodeURIComponent(fieldText(row))
                              }
                            >
                              {c.r12_asset_inspect_row} {fieldText(row)}{' '}
                            </Link>
                          ))}
                        {Boolean(finding.values || finding.record) && (
                          <details>
                            <summary>{c.r3_main_view_original}</summary>
                            <p className={styles.paragraph}>{fieldText(finding.values || finding.record)}</p>
                          </details>
                        )}
                      </article>
                    );
                  })}
                </section>
              )}
              <AssetSources record={r} />
              {p.record_type === 'analysis_run' && typeof p.dataset_id === 'string' && (
                <Link to={'/datasets/' + encodeURIComponent(p.dataset_id)}>{c.r12_asset_original}</Link>
              )}
              {r.kind === 'data' && (
                <Suspense>
                  <LegacyBlock page={false}>
                    {historical ? (
                      requested &&
                      !inactiveAsset(p) && (
                        <Link to={'/assets/' + encoded + '#data-instances'}>{c.r12_asset_current_rows}</Link>
                      )
                    ) : (
                      <>
                        <Lineage assetId={id} />
                        <Instances standardId={id} />
                      </>
                    )}
                  </LegacyBlock>
                </Suspense>
              )}
            </>
          )}
          {editing && canEdit && (
            <AssetRecordEditor record={r} onClose={() => setEditing(false)} onSave={saved} />
          )}
          {place && canEdit && primary && (
            <Suspense>
              <LegacyBlock page={false}>
                <Placement
                  entity={r}
                  onClose={() => setPlace(false)}
                  onSaved={() => {
                    setPlace(false);
                    saved();
                  }}
                />
              </LegacyBlock>
            </Suspense>
          )}
        </div>
      )}
    </PageLayout>
  );
}
