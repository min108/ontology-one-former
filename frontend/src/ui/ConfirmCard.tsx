import { Button, Card, Space } from 'antd';
import { terms } from '../i18n/zh-CN';
import styles from './ConfirmCard.module.css';
export function ConfirmCard({
  level,
  title = terms.labels.confirm_title,
  summary,
  impact,
  gates = [],
  onConfirm,
  onCancel,
  confirmLabel = terms.actions.submit,
  busy = false,
  confirmDisabled = false,
}: {
  title?: string;
  level: 'L1' | 'L2' | 'L3';
  summary: string;
  impact: string;
  gates?: string[];
  onConfirm: () => void;
  onCancel: () => void;
  confirmLabel?: string;
  busy?: boolean;
  confirmDisabled?: boolean;
}) {
  return (
    <Card title={title} className={level === 'L1' ? styles.standard : styles.important}>
      <p>{summary}</p>
      <p>
        <strong>{terms.labels.impact}</strong> · <span>{impact}</span>
      </p>
      {gates.length > 0 && (
        <ul aria-label={terms.labels.gates}>
          {gates.map((gate) => (
            <li key={gate}>{gate}</li>
          ))}
        </ul>
      )}
      <Space>
        <Button
          autoInsertSpace={false}
          type="primary"
          loading={busy}
          disabled={confirmDisabled}
          onClick={onConfirm}
        >
          {confirmLabel}
        </Button>
        <Button autoInsertSpace={false} disabled={busy} onClick={onCancel}>
          {terms.actions.cancel}
        </Button>
      </Space>
    </Card>
  );
}
