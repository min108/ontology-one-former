import { Button, Space } from 'antd';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { terms } from '../../../i18n/zh-CN';
import { FilterBar, FoldRow, PageHeader, PageLayout, TechnicalDetails } from '../../../ui';
import { useSessionStore } from '../../../state/session';
import { useScopeStore } from '../../../state/scope';
import { useWorkAction } from '../../build/workbenches/shared';
import { ResourceState, useManagementSession, useResource } from '../shared';
import s from '../../build/Build.module.css';
import { c, l, date, state, type Application, type Directory, type Issued, type Options } from './model';
import GrantEditor from './GrantEditor';
import { CredentialChange, Once } from './Credentials';
function Guide({ data, canAudit }: { data: Directory; canAudit: boolean }) {
  const [feedback, setFeedback] = useState('');
  const url = new URL(data.endpoint, window.location.origin).href;
  const config = JSON.stringify(
    {
      mcpServers: {
        'ontology-one': {
          type: 'http',
          url: 'https://ONTOLOGY_HOST' + data.endpoint,
          headers: { Authorization: 'Bearer <APPLICATION_TOKEN>' },
        },
      },
    },
    null,
    2,
  );
  return (
    <FoldRow title={l.r3_integration_information} summary={l.r3_integration_information_summary}>
      <p>{c.note}</p>
      <p>{c.results}</p>
      <Space wrap>
        <Link to="/data-sources">{c.maintainMappings}</Link>
        <Link to="/admin/users">{c.manageDelegate}</Link>
        {canAudit && <Link to="/admin/audit">{c.auditSource}</Link>}
      </Space>
      <TechnicalDetails>
        <p>
          {c.endpoint} · <code>{url}</code>
        </p>
        <dl>
          {[
            [c.rows, data.limits.max_rows],
            [c.joinLimit, data.limits.max_join_keys],
            [c.charLimit, data.limits.max_result_bytes],
            [c.timeout, data.limits.timeout_ms],
            [c.concurrent, data.limits.max_concurrent_per_process],
          ].map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <p>{c.configure}</p>
        <pre>{config}</pre>
        <Button
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(config);
              setFeedback(c.copied);
            } catch {
              setFeedback(c.copyFailed);
            }
          }}
        >
          {c.copyConfig}
        </Button>
        {feedback && <p role="status">{feedback}</p>}
      </TechnicalDetails>
    </FoldRow>
  );
}
function Workspace() {
  const { session } = useManagementSession();
  const canAudit = useSessionStore((s) =>
    Boolean(s.session?.user.is_superadmin && s.permission_keys.includes('audit.read')),
  );
  const query = useResource<Directory>('/integrations/applications'),
    options = useResource<Options>('/integrations/applications/options');
  const [search, setSearch] = useState(''),
    [edit, setEdit] = useState<Application | 'new'>(),
    [change, setChange] = useState<{ app: Application; action: 'rotate' | 'revoke' }>(),
    [issue, setIssue] = useState<Issued>();
  const toggle = useWorkAction();
  const reload = () => {
    query.reload();
    options.reload();
  };
  function clear() {
    setEdit(undefined);
    setChange(undefined);
    setIssue(undefined);
  }
  useEffect(() => {
    window.addEventListener('ontology:scope-cleared', clear);
    window.addEventListener('pagehide', clear);
    return () => {
      window.removeEventListener('ontology:scope-cleared', clear);
      window.removeEventListener('pagehide', clear);
    };
  }, []);
  const saved = (value?: Issued) => {
    clear();
    setIssue(value);
    reload();
  };
  const list = query.data?.items.filter((a) =>
    (a.name + ' ' + a.description + ' ' + a.delegate_username)
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const openEdit = (a: Application | 'new') => {
    clear();
    setEdit(a);
  };
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={l.r3_integration_title}
          lead={l.r3_integration_lead}
          primaryAction={{
            label: terms.actions.r3_integration_register,
            onClick: () => openEdit('new'),
            disabled: !options.data || toggle.busy,
          }}
        />
      }
    >
      <FilterBar value={search} onChange={setSearch}>
        <Button onClick={reload}>{terms.actions.identity_refresh}</Button>
      </FilterBar>
      {toggle.feedback}
      {(!query.data || query.error) && <ResourceState error={query.error} reload={reload} />}
      {options.error && <ResourceState error={options.error} reload={reload} />}
      {query.data && list?.length === 0 && <p>{search ? c.noMatches : c.none}</p>}
      {list?.map((app) => {
        const del = options.data?.users.find((u) => u.id === app.delegate_user_id);
        const credentialCount = app.credentials.filter((k) => k.usable).length;
        return (
          <article key={app.id} className={s.card}>
            <h2>{app.name}</h2>
            <p>{app.description}</p>
            <p>
              {app.enabled ? (credentialCount ? c.ready : c.needsCredential) : c.disabled} · {c.delegate} ·{' '}
              {del?.display_name ?? app.delegate_username}
            </p>
            <p>
              {c.toolsCount} {app.tool_scopes.length} · {c.mappingCount} {app.mapping_ids.length} · {c.calls}{' '}
              {app.recent_calls?.total ?? 0} · {c.failures} {app.recent_calls?.failed ?? 0}
            </p>
            {app.recent_calls?.last_call && (
              <p>
                {c.lastCall} · {date(app.recent_calls.last_call)}
              </p>
            )}
            <Space wrap>
              <Button onClick={() => openEdit(app)} disabled={!options.data}>
                {l.r3_integration_edit}
              </Button>
              <Button
                disabled={toggle.busy}
                onClick={() =>
                  void toggle.run(
                    'integration.manage',
                    {
                      change: {
                        action: 'update',
                        application_id: app.id,
                        settings: { expected_version: app.version, enabled: !app.enabled },
                      },
                    },
                    reload,
                  )
                }
              >
                {app.enabled ? l.r3_integration_disable : l.r3_integration_enable}
              </Button>
            </Space>
            <FoldRow title={c.scope} summary={session?.workspace.name}>
              <dl>
                <dt>{c.tools}</dt>
                <dd>
                  {app.tool_scopes
                    .map(
                      (id) =>
                        options.data?.tools.find((item) => item.name === id)?.title ??
                        l.r3_integration_unavailable_tool,
                    )
                    .join('、')}
                </dd>
                <dt>{c.mappings}</dt>
                <dd>
                  {app.mapping_ids.length
                    ? app.mapping_ids
                        .map(
                          (id) =>
                            options.data?.mappings.find((item) => item.id === id)?.title ??
                            l.r3_integration_unavailable_mapping,
                        )
                        .join('、')
                    : c.noMappings}
                </dd>
              </dl>
            </FoldRow>
            <TechnicalDetails>
              <code>{app.id}</code>
              <p>
                {session?.workspace.name} · {app.delegate_username}
              </p>
              <p>{app.tool_scopes.join(' · ')}</p>
              <p>{app.mapping_ids.join(' · ')}</p>
              {app.credentials.map((credential) => (
                <p key={credential.id}>
                  {c.tokenPrefix} · <code>{credential.prefix}…</code> · {date(credential.expires_at)}
                </p>
              ))}
            </TechnicalDetails>
            <FoldRow title={l.r3_integration_credentials} summary={l.r3_integration_credentials_summary}>
              <Space wrap>
                <Button
                  onClick={() => {
                    clear();
                    setChange({ app, action: 'rotate' });
                  }}
                >
                  {l.r3_integration_rotate}
                </Button>
                <Button
                  disabled={!app.credentials.some((k) => k.unusable_reason !== 'revoked')}
                  onClick={() => {
                    clear();
                    setChange({ app, action: 'revoke' });
                  }}
                >
                  {l.r3_integration_revoke}
                </Button>
              </Space>
              {app.credentials.length ? (
                <table>
                  <thead>
                    <tr>
                      {[c.condition, c.issued, c.expires, c.lastUse].map((v) => (
                        <th key={v}>{v}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {app.credentials.map((k) => (
                      <tr key={k.id}>
                        <td>{state(k)}</td>
                        <td>{date(k.created_at)}</td>
                        <td>{date(k.expires_at)}</td>
                        <td>{date(k.last_used_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p>{c.noCredentials}</p>
              )}
            </FoldRow>
          </article>
        );
      })}
      {query.data && <Guide data={query.data} canAudit={canAudit} />}
      {edit && options.data && (
        <GrantEditor
          app={edit === 'new' ? undefined : edit}
          options={options.data}
          onClose={clear}
          onSaved={saved}
        />
      )}
      {change && <CredentialChange {...change} onClose={clear} onSaved={saved} />}
      {issue && <Once issued={issue} onClose={clear} />}
    </PageLayout>
  );
}
export default function IntegrationApplicationsPage() {
  const { session, canManage } = useManagementSession(),
    scope = useScopeStore((s) => s.scopeKey);
  return canManage && session ? (
    <Workspace key={[session.user.id, session.workspace.tenant_id, scope].join('/')} />
  ) : (
    <PageLayout header={<PageHeader title={l.r3_integration_title} />}>
      <p>{l.r3_integration_forbidden}</p>
      <p>{c.disabledReason}</p>
    </PageLayout>
  );
}
