import { Alert, Button, Checkbox, Modal, Select, Space, Switch, Table } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { changeDemoPersona, useSessionStore } from '../../../state/session';
import { terms } from '../../../i18n/zh-CN';
import { PageHeader, PageLayout } from '../../../ui';
import { useRead, invoke } from '../../ontology/objects/model';
import { ResourceState } from '../shared';
import styles from '../../build/Build.module.css';

type PackAction = 'load' | 'clear' | 'restore' | 'connect_construction';
type Restore = {
  items: Record<
    string,
    { retained_total: number; retained: { item: string; title: string; change: string }[] }
  >;
};
type Candidate = {
  tenant: string;
  name: string;
  status: 'empty' | 'ready' | 'archived';
  rows: Record<string, number>;
};
type Spaces = {
  blocking_questions?: boolean;
  enabled: boolean;
  permitted: boolean;
  manage: boolean;
  items: Candidate[];
  personas: { id: string; label: string }[];
};
const c = terms.labels;
const stages = { empty: c.r5_demo_empty, ready: c.r5_demo_ready, archived: c.r5_demo_archived };
const ledgers: Record<string, string> = {
  suppliers: c.r5_demo_parties,
  contracts: c.r5_demo_contracts,
  payments: c.r5_demo_payments,
  deposits: c.r5_demo_deposits,
  financing: c.r11_financing_book,
};

export function DemoSection({ manage = false }: { manage?: boolean }) {
  const query = useRead<Spaces>('demo.spaces', {});
  const session = useSessionStore((s) => s.session);
  const [persona, setPersona] = useState('viewer'),
    [busy, setBusy] = useState(''),
    [error, setError] = useState('');
  const [restoreReport, setRestoreReport] = useState<Restore>();
  const [change, setChange] = useState<{ item: Candidate; action: PackAction }>();
  const clearing = change?.item.tenant === 'world' && change.action === 'clear';
  const preview = useRead<{
    items: { tenant: string; name: string; entities: number; scenarios: number; reports: number }[];
  }>('demo.clear_preview', {}, clearing);
  const [setting, setSetting] = useState<boolean>(),
    [block, setBlock] = useState<boolean>();
  const data = query.data;
  async function act(tenant: string, action: 'enter' | 'exit' | PackAction | 'setting') {
    if (busy) return;
    setError('');
    setBusy(tenant + action);
    try {
      if (action === 'enter' || action === 'exit') {
        await changeDemoPersona(action, tenant, persona);
        return;
      } else if (action === 'setting') {
        await invoke('demo.settings', {
          enabled: setting ?? data?.permitted,
          blocking_questions: block ?? data?.blocking_questions ?? false,
        });
        setSetting(undefined);
        setBlock(undefined);
      } else {
        const result = await invoke<Restore>('demo.manage_pack', { tenant, action, confirm: true });
        setRestoreReport(action === 'restore' && tenant === 'world' ? result : undefined);
      }
      await query.refetch();
      setChange(undefined);
    } catch (e) {
      setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      setBusy('');
    }
  }
  if (!data || query.error)
    return <ResourceState error={query.error?.message} reload={() => void query.refetch()} />;
  return (
    <section className={styles.stack}>
      {manage && (
        <Button onClick={() => void query.refetch()} loading={query.isFetching}>
          {terms.actions.identity_refresh + terms.labels.identity_status}
        </Button>
      )}
      {error && <Alert type="error" role="alert" title={error} />}
      {!data.enabled ? (
        <Alert type="info" title={c.r5_demo_off} />
      ) : (
        <>
          {session?.demo && (
            <Alert
              type="info"
              title={c.r5_demo_prefix + ' · ' + session.workspace.name + ' · ' + session.demo.label}
              action={
                <Button loading={Boolean(busy)} onClick={() => void act('', 'exit')}>
                  {c.r5_demo_exit}
                </Button>
              }
            />
          )}
          {manage && session?.user.role === 'admin' && (
            <details className={styles.card}>
              <summary>{c.r5_demo_settings}</summary>
              <Space wrap>
                <label>
                  {c.r5_demo_allow} <Switch checked={setting ?? data.permitted} onChange={setSetting} />
                </label>
                <Checkbox
                  checked={block ?? data.blocking_questions ?? false}
                  onChange={(e) => setBlock(e.target.checked)}
                >
                  {c.r5_demo_block}
                </Checkbox>
                <Button
                  disabled={setting === undefined && block === undefined}
                  loading={busy === 'setting'}
                  onClick={() => void act('', 'setting')}
                >
                  {c.r4bl_save}
                </Button>
              </Space>
            </details>
          )}
          <Space wrap>
            <Link to="/showcase">{c.r11_tour}</Link>
            {manage &&
              data.manage &&
              (['load', 'restore', 'connect_construction', 'clear'] as const).map((action) => (
                <Button
                  key={action}
                  disabled={Boolean(busy)}
                  onClick={() =>
                    setChange({
                      item: { tenant: 'world', name: c.r11_world, status: 'ready', rows: {} },
                      action,
                    })
                  }
                >
                  {
                    {
                      load: c.r11_world_load,
                      restore: c.r11_world_restore,
                      connect_construction: c.r11_world_connect,
                      clear: c.r11_world_clear,
                    }[action]
                  }
                </Button>
              ))}
          </Space>
          {manage && data.manage && restoreReport && (
            <section aria-label={c.r11_restore_report}>
              <h2>{c.r11_restore_report}</h2>
              {Object.entries(restoreReport.items).map(([key, row]) => (
                <details key={key}>
                  <summary>
                    {data.items.find((item) => item.tenant === key)?.name ?? key} · {c.r11_retained}{' '}
                    {row.retained_total}
                  </summary>
                  <ul>
                    {row.retained.map((item) => (
                      <li key={item.item}>
                        {item.title} · {item.change === 'added' ? c.r11_added : c.r11_modified}
                      </li>
                    ))}
                  </ul>
                </details>
              ))}
            </section>
          )}
          {data.permitted && (
            <label className={styles.toolbar}>
              {c.r5_demo_persona}{' '}
              <Select
                aria-label={c.r5_demo_persona}
                value={persona}
                onChange={setPersona}
                options={data.personas.map((p) => ({ value: p.id, label: p.label }))}
              />
            </label>
          )}
          <Table<Candidate>
            rowKey="tenant"
            pagination={false}
            dataSource={data.items}
            locale={{ emptyText: data.permitted ? c.r5_demo_no_space : c.r5_demo_disabled }}
            columns={[
              { title: c.organization, dataIndex: 'name', render: (_, item) => <strong>{item.name}</strong> },
              { title: c.r4bl_status, dataIndex: 'status', render: (_, item) => stages[item.status] },
              {
                title: c.r5_demo_books,
                dataIndex: 'rows',
                render: (_, item) =>
                  Object.entries(item.rows)
                    .map(([k, n]) => (ledgers[k] ?? k) + ' ' + n)
                    .join(' · ') || '—',
              },
              {
                title: c.r5_demo_action,
                key: 'actions',
                render: (_, item) => (
                  <Space wrap>
                    {data.permitted && item.status === 'ready' && (
                      <Button
                        type="primary"
                        disabled={Boolean(busy) || (persona === 'group_officer' && item.tenant !== 'demo-hq')}
                        onClick={() => void act(item.tenant, 'enter')}
                      >
                        {c.r5_demo_enter}
                      </Button>
                    )}
                    {manage && data.manage && (
                      <Button
                        disabled={Boolean(busy)}
                        onClick={() =>
                          setChange({ item, action: item.status === 'ready' ? 'clear' : 'load' })
                        }
                      >
                        {item.status === 'ready' ? c.r5_demo_clear : c.r5_demo_load}
                      </Button>
                    )}
                  </Space>
                ),
              },
            ]}
          />
          <Modal
            open={Boolean(change)}
            title={
              change?.action === 'restore'
                ? c.r11_world_restore
                : change?.action === 'connect_construction'
                  ? c.r11_world_connect
                  : change?.action === 'clear'
                    ? c.r5_demo_clear
                    : c.r5_demo_load
            }
            onCancel={() => {
              if (!busy) setChange(undefined);
            }}
            confirmLoading={Boolean(busy)}
            okButtonProps={{
              danger: clearing,
              disabled: clearing && (preview.isFetching || !preview.data || Boolean(preview.error)),
            }}
            onOk={() => change && void act(change.item.tenant, change.action)}
            okText={c.r5_demo_confirm}
            cancelText={terms.actions.cancel}
          >
            <p>
              {change?.item.name} ·{' '}
              {clearing
                ? c.r11_clear_impact
                : change?.action === 'clear'
                  ? c.r5_demo_clear_hint
                  : change?.action === 'restore'
                    ? c.r11_restore_impact
                    : change?.action === 'connect_construction'
                      ? c.r11_connect_impact
                      : c.r5_demo_load_hint}
            </p>
            {clearing &&
              (preview.error ? (
                <Alert type="error" title={preview.error.message} />
              ) : (
                <ul>
                  {preview.data?.items.map((row) => (
                    <li key={row.tenant}>
                      {row.name} · {c.r11_clear_entities} {row.entities} · {c.r11_clear_scenarios}{' '}
                      {row.scenarios} · {c.r11_clear_reports} {row.reports}
                    </li>
                  ))}
                </ul>
              ))}
            {error && <Alert type="error" title={error} />}
          </Modal>
        </>
      )}
    </section>
  );
}
export default function DemoSpace() {
  const session = useSessionStore((s) => s.session);
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={c.r5_demo_title}
          lead={c.r5_demo_intro}
          extra={session?.user.role === 'admin' && <Link to="/admin/demo">{c.r5_demo_manage}</Link>}
        />
      }
    >
      <DemoSection />
    </PageLayout>
  );
}
