import { Alert, Button, Input, InputNumber, Modal, Space } from 'antd';
import { useRef, useState } from 'react';
import { useWorkspaceDraftGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { useWorkAction } from '../../build/workbenches/shared';
import styles from '../../build/Build.module.css';
import { c, l, date, type Application, type Issued } from './model';
export function CredentialChange({
  app,
  action,
  onClose,
  onSaved,
}: {
  app: Application;
  action: 'rotate' | 'revoke';
  onClose: () => void;
  onSaved: (issue?: Issued) => void;
}) {
  const [reason, setReason] = useState(''),
    [days, setDays] = useState(30);
  const run = useWorkAction();
  useWorkspaceDraftGuard({ reason, days });
  return (
    <Modal
      open
      title={action === 'rotate' ? l.r3_integration_rotate : l.r3_integration_revoke}
      okText={action === 'rotate' ? l.r3_integration_rotate_confirm : l.r3_integration_revoke_confirm}
      cancelText={terms.actions.cancel}
      confirmLoading={run.busy}
      okButtonProps={{ disabled: !reason.trim() || (action === 'rotate' && (!days || days > 90)) }}
      onCancel={() => {
        if (!run.busy) onClose();
      }}
      onOk={() =>
        void run.run<Issued | Application>(
          'integration.manage',
          {
            change: {
              action,
              application_id: app.id,
              settings: {
                expected_version: app.version,
                reason: reason.trim(),
                ...(action === 'rotate' ? { expires_days: days } : {}),
              },
            },
          },
          (result) => onSaved('credential' in result ? result : undefined),
        )
      }
    >
      <div className={styles.stack}>
        <p>
          {app.name} · {action === 'rotate' ? c.replaceNote : c.revokeNote}
        </p>
        <label>
          {l.r3_integration_reason}
          <Input.TextArea value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} />
        </label>
        {action === 'rotate' && (
          <label>
            {c.days}
            <InputNumber
              aria-label={c.days}
              value={days}
              min={1}
              max={90}
              precision={0}
              onChange={(v) => setDays(v ?? 0)}
            />
          </label>
        )}
        {run.feedback}
      </div>
    </Modal>
  );
}
export function Once({ issued, onClose }: { issued: Issued; onClose: () => void }) {
  const [visible, setVisible] = useState(false),
    [copied, setCopied] = useState(false),
    [error, setError] = useState('');
  const field = useRef<HTMLInputElement>(null);
  const clear = () => {
    if (field.current) field.current.value = '';
    onClose();
  };
  async function copy() {
    try {
      await navigator.clipboard.writeText(issued.credential.token);
      setCopied(true);
      setError('');
    } catch {
      setError(c.copyFailed);
      field.current?.select();
    }
  }
  return (
    <Modal
      open
      title={l.r3_integration_token_title}
      footer={<Button onClick={clear}>{l.r3_integration_token_close}</Button>}
      onCancel={clear}
    >
      <div className={styles.stack}>
        <p>
          {issued.application.name} · {date(issued.credential.expires_at)}
        </p>
        <p>{c.tokenNote}</p>
        <label>
          {l.r3_integration_token}
          <input
            ref={field}
            aria-label={l.r3_integration_token}
            type={visible ? 'text' : 'password'}
            value={issued.credential.token}
            autoComplete="off"
            spellCheck={false}
            readOnly
          />
        </label>
        <Space>
          <Button onClick={() => setVisible(!visible)}>{visible ? c.hide : c.show}</Button>
          <Button onClick={() => void copy()}>{copied ? c.copied : c.copy}</Button>
        </Space>
        {error && <Alert role="alert" type="info" title={error} />}
      </div>
    </Modal>
  );
}
