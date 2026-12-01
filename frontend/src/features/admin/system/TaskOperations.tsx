import { useState } from 'react';
import statusStyles from '../../../ui/StatusTag.module.css';
import { CheckCircle2, CircleX } from 'lucide-react';
import { Alert, Button, Select, Space, Table, Tag } from 'antd';
import { api } from '../../../api/client';
import { formatDateTime } from '../../../ui/dateTime';
import { copy, ResourceState, useResource } from '../shared';
import styles from '../Admin.module.css';

const states = {
  queued: copy.r12_queued,
  running: copy.r12_running,
  retry: copy.r12_retrying,
  completed: copy.r12_completed,
  failed: copy.r12_failed,
  cancelled: copy.r12_cancelled,
};
const checks = {
  database: copy.r12_database,
  migration: copy.r12_migration,
  storage: copy.r12_storage,
  queue: copy.r12_queue,
  runtime: copy.r12_runtime,
  worker: copy.r12_worker,
  assistant: copy.r12_assistant,
};
const jobs = {
  material_extract: copy.r12_material_extract,
  experience_analysis: copy.r12_experience_analysis,
  special_refinement: copy.r12_special_refinement,
  recipe_run: copy.r12_recipe_run,
  agent_run: copy.r12_agent_run,
  index_rebuild: copy.r12_index_rebuild,
  release_snapshot: copy.r12_release_snapshot,
  meta_backfill: copy.r12_meta_backfill,
  ask_remind: copy.r12_ask_remind,
  retention_cleanup: copy.r12_due_approval,
};
type Row = {
  job_id: string;
  kind: keyof typeof jobs;
  status: keyof typeof states;
  attempts: number;
  max_attempts: number;
  can_retry: boolean;
};
type Results = {
  ready: boolean;
  checks: Record<keyof typeof checks, boolean>;
  items: Row[];
  total: number;
  schedules: { job_kind: keyof typeof jobs; next_due_at: string }[];
};
export default function TaskOperations() {
  const [page, setPage] = useState(1),
    [status, setStatus] = useState(''),
    [busy, setBusy] = useState(''),
    [error, setError] = useState(''),
    [notice, setNotice] = useState('');
  const state = useResource<Results>(
    '/v2/system/operations?' + new URLSearchParams({ page: String(page), status }),
  );
  const result = state.data;
  async function retry(row: Row) {
    setBusy(row.job_id);
    setError('');
    setNotice('');
    try {
      await api('/jobs/' + encodeURIComponent(row.job_id) + '/retry', { method: 'POST' });
      setNotice(copy.r12_requeued);
      state.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : copy.admin_failure);
    } finally {
      setBusy('');
    }
  }
  return (
    <section className={styles.section} aria-label={copy.r12_queue}>
      <h2>{copy.r12_ready}</h2>
      {result && (
        <Space wrap>
          {(Object.keys(result.checks) as (keyof typeof checks)[]).map((key) => (
            <Tag
              key={key}
              className={
                statusStyles.tag + ' ' + (result.checks[key] ? statusStyles.success : statusStyles.danger)
              }
              icon={
                result.checks[key] ? (
                  <CheckCircle2 aria-hidden="true" size={14} />
                ) : (
                  <CircleX aria-hidden="true" size={14} />
                )
              }
            >
              {checks[key]} · {result.checks[key] ? copy.r12_ok : copy.r12_abnormal}
            </Tag>
          ))}
        </Space>
      )}
      <h2>{copy.r12_queue}</h2>
      <Space wrap>
        <Select
          aria-label={copy.r12_filter_jobs}
          value={status}
          onChange={(v) => {
            setStatus(v);
            setPage(1);
          }}
          options={[
            { value: '', label: copy.r12_all_jobs },
            ...Object.entries(states).map(([value, label]) => ({ value, label })),
          ]}
        />
        <Button onClick={state.reload}>{copy.r12_refresh_queue}</Button>
      </Space>
      {error && <Alert type="error" title={error} />} {notice && <Alert type="success" title={notice} />}
      {!result ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <>
          <Table<Row>
            rowKey="job_id"
            dataSource={result.items}
            pagination={{
              current: page,
              total: result.total,
              pageSize: 25,
              showSizeChanger: false,
              onChange: setPage,
            }}
            locale={{ emptyText: copy.r12_no_jobs }}
            columns={[
              {
                title: copy.r12_job_kind,
                render: (_, row) => (
                  <>
                    {jobs[row.kind] ?? copy.r12_other_job}
                    <div>{row.job_id}</div>
                  </>
                ),
              },
              { title: copy.r12_job_state, render: (_, row) => states[row.status] },
              { title: copy.r12_attempts, render: (_, row) => row.attempts + ' / ' + row.max_attempts },
              {
                title: copy.identity_actions,
                render: (_, row) =>
                  row.can_retry && (
                    <Button disabled={!!busy} loading={busy === row.job_id} onClick={() => void retry(row)}>
                      {copy.admin_retry}
                    </Button>
                  ),
              },
            ]}
          />
          {result.schedules.length > 0 && (
            <details>
              <summary>{copy.r12_schedule}</summary>
              <ul>
                {result.schedules.map((r) => (
                  <li key={r.job_kind}>
                    {jobs[r.job_kind] ?? copy.r12_other_job} · {formatDateTime(r.next_due_at)}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}
