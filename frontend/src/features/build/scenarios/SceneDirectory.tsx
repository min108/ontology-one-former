import { Alert, Button, Input, Table } from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useSessionStore } from '../../../state/session';
import { isReadingRole } from '../../../app/navigation';
import { ConfirmCard, FoldRow, PageHeader, PageLayout } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import { invoke, useRead } from '../../ontology/objects/model';
import { useLifetime } from '../shared';
import layout from '../Build.module.css';
import { c, labels, stepNames, type ShortScene } from './model';

export default function SceneDirectory() {
  const [term, setTerm] = useState(''),
    [offset, setOffset] = useState(0);
  const [title, setTitle] = useState(''),
    [proposition, setProposition] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const nav = useNavigate(),
    life = useLifetime();
  const allowed = useSessionStore(
    (s) => s.permission_keys.includes('scenario.propose') && !s.session?.workspace.readonly,
  );
  const reader = useSessionStore((s) => isReadingRole(s.session?.user.role));
  const canMigrate = useSessionStore(
    (st) => st.permission_keys.includes('build.edit') && !st.session?.workspace.readonly,
  );
  const history = useRead<{ items: { id: string; title: string; version: number }[] }>(
    'scenario.historical',
    {},
    canMigrate,
  );
  const [prior, setPrior] = useState<{ id: string; title: string; version: number }>();
  async function migrate() {
    if (!prior || busy) return;
    setBusy(true);
    setError('');
    const signal = life.current?.signal;
    try {
      const out = await invoke<{ scenario_id: string }>(
        'scenario.migrate_project',
        { project_id: prior.id, version: prior.version },
        signal,
      );
      if (!signal?.aborted) await nav('/build/scenarios/' + out.scenario_id);
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  const data = useRead<{ items: ShortScene[]; total: number }>('scenario.list', { search: term, offset });
  async function start() {
    if (busy || !title.trim() || !proposition.trim()) return;
    const signal = life.current?.signal;
    setBusy(true);
    setError('');
    try {
      const res = await invoke<{ scenario_id: string }>(
        'scenario.propose',
        { title: title.trim(), proposition: proposition.trim() },
        signal,
      );
      if (!signal?.aborted) await nav('/build/scenarios/' + encodeURIComponent(res.scenario_id));
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <PageLayout variant="list" header={<PageHeader title={c.r6_scenes} lead={c.r6_scenes_help} />}>
      {allowed && (
        <section className={layout.card}>
          <FoldRow title={c.r6_scene_start} summary={c.r6_proposition}>
            <form
              className={layout.stack}
              onSubmit={(e) => {
                e.preventDefault();
                void start();
              }}
            >
              <label>
                {c.r6_scene_name}
                <Input value={title} maxLength={100} required onChange={(e) => setTitle(e.target.value)} />
              </label>
              <label>
                {c.r6_proposition}
                <Input.TextArea
                  required
                  maxLength={500}
                  value={proposition}
                  onChange={(e) => setProposition(e.target.value)}
                />
              </label>
              <Button type="primary" htmlType="submit" loading={busy}>
                {c.r6_scene_start}
              </Button>
              {error && <Alert type="error" role="alert" title={error} />}
            </form>
          </FoldRow>
        </section>
      )}
      <Input.Search
        aria-label={c.r6_search_scene}
        placeholder={c.r6_search_scene}
        onSearch={(v) => {
          setTerm(v);
          setOffset(0);
        }}
      />
      {data.error || !data.data ? (
        <ResourceState error={data.error?.message} reload={() => void data.refetch()} />
      ) : (
        <Table
          rowKey="id"
          dataSource={data.data.items}
          pagination={{
            total: data.data.total,
            pageSize: 40,
            current: 1 + offset / 40,
            onChange: (p) => setOffset((p - 1) * 40),
            showSizeChanger: false,
          }}
          columns={[
            {
              title: c.r6_scene_name,
              render: (_, s) => <Link to={'/build/scenarios/' + s.id}>{s.title}</Link>,
            },
            { title: c.r6_proposition, dataIndex: 'proposition' },
            {
              title: c.r6_scene_stage,
              render: (_, s) => labels[s.lifecycle] + ' · ' + stepNames[s.current_step - 1],
            },
            { title: c.r6_my_role, render: (_, s) => labels[s.membership] || c.r6_no_membership },
          ]}
        />
      )}
      {!!history.data?.items.length && (
        <FoldRow title={c.r6_migrate_title} summary={history.data.items.length}>
          {history.data.items.map((p) => (
            <p key={p.id}>
              {p.title} <Button onClick={() => setPrior(p)}>{c.r6_migrate_action}</Button>
            </p>
          ))}
          {prior && (
            <ConfirmCard
              level="L2"
              summary={prior.title}
              impact={c.r6_migrate_impact}
              confirmLabel={c.r6_confirm_action}
              onConfirm={() => void migrate()}
              onCancel={() => setPrior(undefined)}
              busy={busy}
            />
          )}
          {error && <Alert role="alert" type="error" title={error} />}
        </FoldRow>
      )}
      {!reader && <Link to="/projects">{c.r6_historical_projects}</Link>}
    </PageLayout>
  );
}
