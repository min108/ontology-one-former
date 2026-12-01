import { useEffect, useState } from 'react';
import { Alert, Modal, Select, Space, Spin } from 'antd';
import { terms } from '../../i18n/zh-CN';
import type { User } from '../identity/contracts';
import { invoke } from '../ontology/objects/model';

const l = terms.labels;
const kinds = {
  module: l.r12_module,
  maintainer: l.r12_maintainer,
  element: l.r12_element,
  task: l.r12_task,
  changeset: l.r12_changeset,
  followup: l.r12_followup,
  ask_received: l.r12_ask_received,
  ask_sent: l.r12_ask_sent,
};
type Item = { kind: keyof typeof kinds; id: string; title: string };
type Result = { items: Item[] };
export function HandoffDialog({
  source,
  users,
  onClose,
  onApplied,
}: {
  source: User;
  users: User[];
  onClose: () => void;
  onApplied: () => void;
}) {
  const [items, setItems] = useState<Item[]>([]),
    [busy, setBusy] = useState(true),
    [error, setError] = useState(''),
    [applied, setApplied] = useState(false);
  const [selected, setSelected] = useState<string>(),
    [successor, setSuccessor] = useState<string>();
  useEffect(() => {
    let current = true;
    invoke<Result>('user.handoff', { action: 'list', user_id: source.id })
      .then((r) => {
        if (current) setItems(r.items);
      })
      .catch((e) => {
        if (current) setError(e.message);
      })
      .finally(() => {
        if (current) setBusy(false);
      });
    return () => {
      current = false;
    };
  }, [source.id]);
  const popupParent = (trigger: HTMLElement) => trigger.parentElement || trigger;
  const value = (i: Item) => JSON.stringify([i.kind, i.id]);
  async function transfer() {
    const item = items.find((i) => value(i) === selected);
    if (!item || !successor || busy) return;
    setError('');
    setApplied(false);
    setBusy(true);
    try {
      const result = await invoke<Result>('user.handoff', {
        action: 'transfer',
        user_id: source.id,
        item_id: item.id,
        kind: item.kind,
        successor_id: successor,
        confirm: true,
      });
      setItems(result.items);
      setSelected(undefined);
      setSuccessor(undefined);
      setApplied(true);
      onApplied();
    } catch (e) {
      setError(e instanceof Error ? e.message : l.r2_failure);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      mask={{ closable: false }}
      title={source.display_name + ' · ' + l.r12_handoff}
      onCancel={() => {
        if (!busy) onClose();
      }}
      onOk={() => void transfer()}
      okText={l.r12_confirm_handoff}
      confirmLoading={busy}
      okButtonProps={{ disabled: !selected || !successor || busy, 'aria-label': l.r12_confirm_handoff }}
    >
      <Space orientation="vertical" size="middle" className="ant-space-block">
        {busy && <Spin />}
        {error && <Alert type="error" title={error} />}
        {applied && <Alert type="success" title={l.r12_transferred} />}
        {!busy && !error && items.length === 0 && <p>{l.r12_empty_handoff}</p>}
        {items.length > 0 && (
          <>
            <Select
              getPopupContainer={popupParent}
              showSearch={{ optionFilterProp: 'label' }}
              aria-label={l.r12_pick_item}
              placeholder={l.r12_pick_item}
              value={selected}
              onChange={setSelected}
              options={items.map((i) => ({ value: value(i), label: kinds[i.kind] + ' · ' + i.title }))}
            />
            <Select
              getPopupContainer={popupParent}
              aria-label={l.r12_successor}
              placeholder={l.r12_successor}
              value={successor}
              onChange={setSuccessor}
              showSearch={{ optionFilterProp: 'label' }}
              options={users
                .filter(
                  (u) => u.id !== source.id && u.is_active && u.home_tenant_id === source.home_tenant_id,
                )
                .map((u) => ({ value: u.id, label: u.display_name + ' · ' + terms.roles[u.role] }))}
            />
          </>
        )}
      </Space>
    </Modal>
  );
}
