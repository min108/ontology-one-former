import { Button, Checkbox, Input, InputNumber, Modal, Space } from 'antd';
import { useState } from 'react';
import { useWorkspaceDraftGuard } from '../../../app/useWorkspaceGuard';
import { terms } from '../../../i18n/zh-CN';
import { TechnicalDetails } from '../../../ui';
import { useWorkAction } from '../../build/workbenches/shared';
import s from '../../build/Build.module.css';
import { c, l, type Application, type Options, type Issued } from './model';
function toggle(values: string[], id: string) {
  return values.includes(id) ? values.filter((x) => x !== id) : [...values, id];
}
export default function GrantEditor({
  app,
  options,
  onClose,
  onSaved,
}: {
  app?: Application;
  options: Options;
  onClose: () => void;
  onSaved: (issued?: Issued) => void;
}) {
  const act = useWorkAction();
  const [name, setName] = useState(app?.name ?? ''),
    [description, setDescription] = useState(app?.description ?? ''),
    [delegate, setDelegate] = useState(app?.delegate_user_id ?? ''),
    [days, setDays] = useState(30),
    [tools, setTools] = useState(app?.tool_scopes ?? ['ontology_discover']),
    [mappings, setMappings] = useState(app?.mapping_ids ?? []),
    [query, setQuery] = useState(''),
    [confirmed, setConfirmed] = useState(false);
  useWorkspaceDraftGuard({ name, description, delegate, days, tools, mappings, confirmed });
  const invalidMaps = mappings.filter((id) => !options.mappings.some((x) => x.id === id)),
    invalidTools = tools.filter((id) => !options.tools.some((x) => x.name === id));
  const allowed = Boolean(
    confirmed &&
    name.trim() &&
    delegate &&
    tools.length &&
    tools.length <= 20 &&
    mappings.length <= 100 &&
    !invalidMaps.length &&
    !invalidTools.length &&
    days >= 1 &&
    days <= 90,
  );
  const submit = () => {
    if (!allowed) return;
    const common = {
      name: name.trim(),
      description: description.trim(),
      tool_scopes: tools,
      mapping_ids: mappings,
    };
    const change = app
      ? { action: 'update', application_id: app.id, settings: { ...common, expected_version: app.version } }
      : { action: 'register', settings: { ...common, delegate_user_id: delegate, expires_days: days } };
    void act.run<Application | Issued>('integration.manage', { change }, (out) =>
      onSaved('credential' in out ? out : undefined),
    );
  };
  return (
    <Modal
      open
      width="min(var(--zy-drawer-wide), 95vw)"
      title={app ? l.r3_integration_edit : terms.actions.r3_integration_register}
      onCancel={() => {
        if (!act.busy) onClose();
      }}
      okText={app ? l.r3_integration_save : l.r3_integration_create}
      cancelText={terms.actions.cancel}
      confirmLoading={act.busy}
      okButtonProps={{ disabled: !allowed }}
      onOk={submit}
    >
      <div className={s.stack}>
        <label>
          {l.r3_integration_name}
          <Input
            value={name}
            maxLength={160}
            onChange={(e) => {
              setName(e.target.value);
              setConfirmed(false);
            }}
          />
        </label>
        <label>
          {l.r3_integration_delegate}
          <select
            aria-label={l.r3_integration_delegate}
            value={delegate}
            disabled={Boolean(app)}
            onChange={(e) => {
              setDelegate(e.target.value);
              setConfirmed(false);
            }}
          >
            <option value="">—</option>
            {options.users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.display_name} · {u.username}
              </option>
            ))}
            {app && !options.users.some((u) => u.id === delegate) && (
              <option value={delegate}>{app.delegate_username}</option>
            )}
          </select>
        </label>
        <label>
          {l.r3_integration_description}
          <Input.TextArea
            rows={2}
            value={description}
            maxLength={2000}
            onChange={(e) => {
              setDescription(e.target.value);
              setConfirmed(false);
            }}
          />
        </label>
        <fieldset>
          <legend>{c.tools}</legend>
          {(['v1', 'v2'] as const).map((group) => (
            <details key={group} open={group === 'v1' || undefined}>
              <summary>{c[group]}</summary>
              <div className={s.stack}>
                {options.tools
                  .filter((t) => t.version === group)
                  .map((t) => (
                    <div key={t.name}>
                      <Checkbox
                        checked={tools.includes(t.name)}
                        disabled={!tools.includes(t.name) && tools.length >= 20}
                        onChange={() => {
                          setTools(toggle(tools, t.name));
                          setConfirmed(false);
                        }}
                      >
                        {t.title}
                      </Checkbox>
                      <TechnicalDetails>
                        <code>{t.name}</code>
                        <p>{t.description}</p>
                      </TechnicalDetails>
                    </div>
                  ))}
              </div>
            </details>
          ))}
          {invalidTools.map((id) => (
            <p key={id}>
              {l.r3_integration_unavailable_tool}
              <TechnicalDetails>{id}</TechnicalDetails>
              <Button
                onClick={() => {
                  setTools(toggle(tools, id));
                  setConfirmed(false);
                }}
              >
                {c.unavailable}
              </Button>
            </p>
          ))}
        </fieldset>
        <fieldset>
          <legend>
            {c.mappings} · {mappings.length}
          </legend>
          <Input.Search
            aria-label={c.search}
            placeholder={c.search}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          {invalidMaps.map((id) => (
            <p key={id}>
              {l.r3_integration_unavailable_mapping}
              <TechnicalDetails>{id}</TechnicalDetails>
              <Button
                onClick={() => {
                  setMappings(toggle(mappings, id));
                  setConfirmed(false);
                }}
              >
                {c.unavailable}
              </Button>
            </p>
          ))}
          <Space direction="vertical">
            {options.mappings
              .filter((m) => (m.title + m.source_title).includes(query.trim()))
              .map((m) => (
                <Checkbox
                  key={m.id}
                  checked={mappings.includes(m.id)}
                  disabled={!mappings.includes(m.id) && mappings.length >= 100}
                  onChange={() => {
                    setMappings(toggle(mappings, m.id));
                    setConfirmed(false);
                  }}
                >
                  {m.title} · {m.source_title}
                </Checkbox>
              ))}
          </Space>
          {!options.mappings.some((m) => (m.title + m.source_title).includes(query.trim())) && (
            <p>{c.noOptions}</p>
          )}
          {!mappings.length && tools.some((t) => ['ontology_query', 'ontology_join'].includes(t)) && (
            <p>{c.emptyMapping}</p>
          )}
        </fieldset>
        {!app && (
          <label>
            {c.days}
            <InputNumber
              aria-label={c.days}
              min={1}
              max={90}
              precision={0}
              value={days}
              onChange={(v) => {
                setDays(v ?? 0);
                setConfirmed(false);
              }}
            />
          </label>
        )}
        <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
          {l.r3_integration_confirm}
        </Checkbox>
        {act.feedback}
      </div>
    </Modal>
  );
}
