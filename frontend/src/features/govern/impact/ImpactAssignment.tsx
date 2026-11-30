import { Input, Modal } from 'antd';
import { useState } from 'react';
import { useWorkspaceDialogGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import styles from '../../build/Build.module.css';
import { useWorkAction } from '../../build/workbenches/shared';
import { beijingDay, copy, type ImpactReceipt, type ImpactSource, type ImpactTarget } from './model';

export function ImpactAssignment({
  source,
  targets,
  depth,
  close,
  done,
}: {
  source: ImpactSource;
  targets: ImpactTarget[];
  depth: number;
  close: () => void;
  done: (receipt: ImpactReceipt) => void;
}) {
  const action = useWorkAction();
  const [reason, setReason] = useState(''),
    [instruction, setInstruction] = useState(''),
    [owner, setOwner] = useState(''),
    [due, setDue] = useState(() => beijingDay(7));
  useWorkspaceDialogGuard('impact-assignment', { reason, instruction, owner, due });
  const valid =
    reason.trim().length >= 2 &&
    instruction.trim().length >= 4 &&
    owner.trim().length > 0 &&
    due >= beijingDay(0);
  return (
    <Modal
      open
      title={copy.assign}
      okText={copy.assign}
      cancelText={terms.actions.cancel}
      confirmLoading={action.busy}
      okButtonProps={{ disabled: !valid }}
      onCancel={() => {
        if (!action.busy) close();
      }}
      onOk={() =>
        void action.run<ImpactReceipt>(
          'work.impact_assign',
          {
            source_id: source.id,
            source_version: source.version,
            targets: targets.map(({ id, version }) => ({ id, version })),
            depth,
            change_reason: reason.trim(),
            instruction: instruction.trim(),
            owner: owner.trim(),
            due_date: due,
          },
          done,
        )
      }
    >
      <div className={styles.stack}>
        {action.feedback}
        <p>
          {source.title} · V{source.version}
        </p>
        <ul>
          {targets.map((row) => (
            <li key={row.id}>
              {row.title} · V{row.version}
            </li>
          ))}
        </ul>
        <label>
          {copy.reason}
          <Input.TextArea
            aria-label={copy.reason}
            placeholder={copy.reasonLength}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={1500}
          />
        </label>
        <label>
          {copy.requirements}
          <Input.TextArea
            aria-label={copy.requirements}
            placeholder={copy.instructionLength}
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            maxLength={3000}
          />
        </label>
        <label>
          {copy.owner}
          <Input
            aria-label={copy.owner}
            value={owner}
            onChange={(e) => setOwner(e.target.value)}
            maxLength={100}
          />
        </label>
        <label>
          {copy.due}
          <Input
            type="date"
            aria-label={copy.due}
            min={beijingDay(0)}
            value={due}
            onChange={(e) => setDue(e.target.value)}
          />
        </label>
      </div>
    </Modal>
  );
}
