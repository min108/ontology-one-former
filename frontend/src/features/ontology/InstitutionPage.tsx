import { Alert, Button, Input, Modal, Pagination } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { invokeCapability } from '../../api/client';
import type { ElementListResult, ModuleResult, ReleaseDetail, ReleaseList } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { useSessionStore } from '../../state/session';
import { FoldRow, KindTag, PageHeader, PageLayout } from '../../ui';
import { ResourceState, useResource } from '../admin/shared';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';
import { elementHref } from './elementHref';

const copy = terms.labels;
const common = 'MOD-DEFAULT';
const base = '/ontology/institution';
const states = {
  draft: copy.r4bl_draft,
  candidate: copy.r4bl_candidate,
  published: copy.r4bl_published,
  withdrawn: copy.r4bl_withdrawn,
  discarded: copy.r4bl_discarded,
};
const actions = {
  create_draft: copy.r4bl_create_release,
  submit: copy.r4bl_submit_release,
  publish: copy.r4bl_publish_release,
  withdraw: copy.r4bl_withdraw_release,
  discard_draft: copy.r4bl_discard_release,
};
const changeNames = {
  added: copy.r4bl_added,
  changed: copy.r4bl_changed,
  removed: copy.r4bl_removed,
  promoted: copy.r4bl_promoted,
};
type Action = keyof typeof actions;

export default function InstitutionPage({ publicPart = false }: { publicPart?: boolean }) {
  const { key } = useBuildIdentity();
  return <Institution key={key + String(publicPart)} publicPart={publicPart} />;
}

function Institution({ publicPart }: { publicPart: boolean }) {
  const [params, setParams] = useSearchParams();
  const selected = params.get('release');
  const page = Math.max(1, Number(params.get('page')) || 1);
  const lifetime = useLifetime();
  const session = useSessionStore((s) => s.session);
  const module = useResource<ModuleResult>('/v2/modules/' + common);
  const history = useResource<ReleaseList>('/v2/modules/' + common + '/releases');
  const members = useResource<ElementListResult>(
    '/v2/elements?module_id=' + common + '&status=published&page=' + page,
    publicPart,
  );
  const edition = useResource<ReleaseDetail>(
    '/v2/releases/' + encodeURIComponent(selected ?? ''),
    Boolean(selected),
  );
  const [action, setAction] = useState<Action>();
  const [version, setVersion] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const detail = edition.data;
  const previous = useResource<ReleaseDetail>(
    '/v2/releases/' + encodeURIComponent(detail?.previous_release_id ?? ''),
    Boolean(detail?.previous_release_id && detail.diff.removed.length),
  );
  const canManage = Boolean(
    session &&
    !session.workspace.readonly &&
    (session.user.role === 'admin' ||
      (session.user.role === 'modeler' && session.user.id === module.data?.owner_user_id)),
  );
  const canReview = session?.permissions.can_review && !session.workspace.readonly;
  const own = detail && (detail.submitted_by === session?.user.id || detail.created_by === session?.user.id);
  const blocked = Boolean(detail?.missing_dependencies.length || detail?.gates.some((gate) => gate.blocking));

  function prepare(next: Action) {
    setAction(next);
    setError('');
    setMessage('');
    setVersion(next === 'submit' ? (detail?.version ?? '') : '');
    setNote('');
  }
  async function confirm() {
    const signal = lifetime.current?.signal;
    if (!action || busy || signal?.aborted) return;
    setBusy(true);
    setError('');
    try {
      const body =
        action === 'create_draft'
          ? { module_id: common, changelog: note.trim(), ...(version.trim() && { version: version.trim() }) }
          : {
              release_id: selected,
              ...(action === 'submit' && version.trim() && { version: version.trim() }),
            };
      const result = await invokeCapability<ReleaseDetail>('release.' + action, body, { signal });
      if (signal?.aborted) return;
      setAction(undefined);
      setMessage(result.no_changes ? copy.r4bl_no_change : copy.r4bl_publication_done);
      setParams({ release: result.id });
      module.reload();
      history.reload();
      if (selected === result.id) edition.reload();
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={publicPart ? (module.data?.name ?? copy.r4bl_common) : copy.r4bl_institution}
          back={publicPart ? { label: copy.r4bl_institution, href: base } : undefined}
          primaryAction={
            canManage ? { label: actions.create_draft, onClick: () => prepare('create_draft') } : undefined
          }
        />
      }
    >
      {message && <Alert type="success" role="status" title={message} />}
      <div className={styles.stack}>
        {!module.data || module.error ? (
          <ResourceState error={module.error} reload={module.reload} />
        ) : (
          <section className={styles.card}>
            {!publicPart && (
              <h2>
                <Link to={base + '/common'}>{module.data.name}</Link>
              </h2>
            )}
            <p>{module.data.scope_note || copy.r4bl_common_intro}</p>
            {!publicPart && <Link to={base + '/common'}>{copy.r4bl_all_members}</Link>}
          </section>
        )}
        {publicPart && (
          <section className={styles.card}>
            <h2>{copy.r4bl_members}</h2>
            {!members.data || members.error ? (
              <ResourceState error={members.error} reload={members.reload} />
            ) : members.data.data.items.length ? (
              <>
                <ul>
                  {members.data.data.items.map((item) => (
                    <li key={item.id}>
                      <Link to={elementHref(item.id, item.kind)}>{item.title}</Link>{' '}
                      <KindTag kind={item.kind} />
                    </li>
                  ))}
                </ul>
                <Pagination
                  current={page}
                  pageSize={25}
                  total={members.data.data.total}
                  hideOnSinglePage
                  showSizeChanger={false}
                  onChange={(p) => setParams({ page: String(p) })}
                />
              </>
            ) : (
              <p>{copy.r4bl_no_members}</p>
            )}
          </section>
        )}
        <section className={styles.card}>
          <h2>{copy.r4bl_releases}</h2>
          {!history.data || history.error ? (
            <ResourceState error={history.error} reload={history.reload} />
          ) : history.data.items.length ? (
            <ul>
              {history.data.items.map((row) => (
                <li key={row.id}>
                  <Link to={{ search: new URLSearchParams({ release: row.id }).toString() }}>
                    {row.version} · {states[row.status]}
                  </Link>
                  {row.changelog && <span> · {row.changelog}</span>}
                </li>
              ))}
            </ul>
          ) : (
            <p>{copy.r4bl_no_release}</p>
          )}
        </section>
        {selected &&
          (!detail || edition.error ? (
            <ResourceState error={edition.error} reload={edition.reload} />
          ) : (
            <section className={styles.card}>
              <h2>
                {copy.r4bl_release_detail} · {detail.version}
              </h2>
              <p>
                {states[detail.status]} · {copy.r4bl_suggested} {detail.suggested_version}
              </p>
              {detail.changelog && <p>{detail.changelog}</p>}
              <h3>{copy.r4bl_release_changes}</h3>
              {(Object.keys(changeNames) as (keyof typeof changeNames)[]).map((key) =>
                detail.diff[key].length ? (
                  <FoldRow key={key} title={changeNames[key]} summary={String(detail.diff[key].length)}>
                    <ul>
                      {detail.diff[key].map((id) => {
                        const member = (key === 'removed' ? previous.data?.items : detail.items)?.find(
                          (item) => item.entity_id === id,
                        );
                        return (
                          <li key={id}>
                            {typeof member?.snapshot.title === 'string' ? member.snapshot.title : id}
                            {member && (
                              <span>
                                {' '}
                                · {copy.r4bl_pinned} {member.entity_version}
                              </span>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  </FoldRow>
                ) : (
                  <p key={key}>{changeNames[key]} · 0</p>
                ),
              )}
              {blocked && (
                <Alert
                  type="warning"
                  title={copy.r4bl_blocked}
                  description={[
                    ...detail.missing_dependencies,
                    ...detail.gates
                      .filter((g) => g.blocking)
                      .flatMap((g) =>
                        g.checks.filter((check) => check.status === 'fail').map((check) => check.reason),
                      ),
                  ].join('；')}
                />
              )}
              <h3>{copy.r4bl_frozen_members}</h3>
              {detail.items.map((item) => (
                <FoldRow
                  key={item.entity_id}
                  title={String(item.snapshot.title || copy.r4bl_unrecorded)}
                  summary={copy.r4bl_pinned + ' ' + item.entity_version}
                >
                  {typeof item.snapshot.summary === 'string' && <p>{item.snapshot.summary}</p>}
                  <Link to={elementHref(item.entity_id, item.kind)}>{copy.r4bl_open_current}</Link>
                </FoldRow>
              ))}
              <div className={styles.actions}>
                {canManage && detail.status === 'draft' && (
                  <>
                    <Button disabled={blocked} onClick={() => prepare('submit')}>
                      {actions.submit}
                    </Button>
                    <Button onClick={() => prepare('discard_draft')}>{actions.discard_draft}</Button>
                  </>
                )}
                {canReview &&
                  detail.status === 'candidate' &&
                  (own ? (
                    <p>{copy.r4bl_release_permission}</p>
                  ) : (
                    <Button type="primary" onClick={() => prepare('publish')}>
                      {actions.publish}
                    </Button>
                  ))}
                {canReview && detail.status === 'published' && (
                  <Button onClick={() => prepare('withdraw')}>{actions.withdraw}</Button>
                )}
              </div>
            </section>
          ))}
      </div>
      <Modal
        open={Boolean(action)}
        title={action ? actions[action] : undefined}
        onOk={() => void confirm()}
        onCancel={() => !busy && setAction(undefined)}
        confirmLoading={busy}
        okText={copy.r4bl_confirm}
        cancelText={copy.r4bl_cancel}
      >
        {error && <Alert type="error" role="alert" title={error} />}
        {(action === 'create_draft' || action === 'submit') && (
          <label className={styles.field}>
            {copy.r4bl_edition}
            <Input value={version} maxLength={20} onChange={(e) => setVersion(e.target.value)} />
          </label>
        )}
        {action === 'create_draft' ? (
          <label className={styles.field}>
            {copy.r4bl_changelog}
            <Input.TextArea maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
        ) : (
          <p>
            {detail?.version} · {detail?.changelog}
          </p>
        )}
      </Modal>
    </PageLayout>
  );
}
