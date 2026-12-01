import { useState } from 'react';
import { Alert, Button, Modal, Table } from 'antd';
import { terms } from '../../i18n/zh-CN';
import { invoke } from '../ontology/objects/model';
import styles from '../identity/Identity.module.css';

const c = terms.labels;
const actions = {
  create: c.r12_create,
  update: c.r12_update,
  disable: c.r12_disable,
  unchanged: c.r12_unchanged,
  suspended: c.r12_suspended,
};
type Row = { number: string; name: string; tenant: string; action: keyof typeof actions; pending: number };
type Report = { items: Row[]; preview_hash: string; applied?: boolean };
type Source = { format: 'xlsx' | 'csv'; content: string };

export function RosterImport({ onApplied }: { onApplied: () => void }) {
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const [source, setSource] = useState<Source>(),
    [report, setReport] = useState<Report>();
  async function select(file?: File) {
    setReport(undefined);
    setSource(undefined);
    setError('');
    if (!file) return;
    if (file.size > 512 * 1024 || !/\.(?:csv|xlsx)$/i.test(file.name)) {
      setError(c.r12_file_size);
      return;
    }
    setBusy(true);
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let binary = '';
      for (let offset = 0; offset < bytes.length; offset += 8192)
        binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
      const input: Source = { format: /\.xlsx$/i.test(file.name) ? 'xlsx' : 'csv', content: btoa(binary) };
      const preview = await invoke<Report>('user.import', { action: 'preview', ...input });
      setSource(input);
      setReport(preview);
    } catch (e) {
      setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      setBusy(false);
    }
  }
  async function apply() {
    if (!source || !report || busy) return;
    setBusy(true);
    setError('');
    try {
      setReport(
        await invoke<Report>('user.import', {
          action: 'apply',
          ...source,
          preview_hash: report.preview_hash,
          confirm: true,
        }),
      );
      setSource(undefined);
      onApplied();
    } catch (e) {
      setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      <Button
        onClick={() => {
          setOpen(true);
          setError('');
          setReport(undefined);
          setSource(undefined);
        }}
      >
        {c.r12_roster}
      </Button>
      <Modal
        open={open}
        destroyOnHidden
        mask={{ closable: !source && !busy }}
        title={c.r12_roster}
        confirmLoading={busy}
        okButtonProps={{ disabled: !source || !report || busy, 'aria-label': c.r12_apply }}
        okText={c.r12_apply}
        onOk={() => void apply()}
        onCancel={() => {
          if (!busy) setOpen(false);
        }}
      >
        <p className={styles.help}>{c.r12_roster_help}</p>
        <input
          type="file"
          accept=".csv,.xlsx"
          aria-label={c.r12_preview}
          disabled={busy}
          onChange={(e) => void select(e.target.files?.[0])}
        />
        {error && <Alert type="error" title={error} />}
        {report?.applied && <Alert type="success" title={c.r12_imported} />}
        {report && (
          <Table<Row>
            rowKey="number"
            dataSource={report.items}
            pagination={{ pageSize: 8 }}
            columns={[
              { title: c.r12_number, dataIndex: 'number' },
              { title: c.r12_name, dataIndex: 'name' },
              { title: c.r12_organization, dataIndex: 'tenant' },
              { title: c.r12_handled, render: (_, r) => actions[r.action] },
              { title: c.r12_pending, dataIndex: 'pending' },
            ]}
          />
        )}
      </Modal>
    </div>
  );
}
