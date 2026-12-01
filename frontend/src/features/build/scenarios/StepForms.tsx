import { Button, Checkbox, Input, InputNumber, Select } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { FoldRow } from '../../../ui';
import { useRead } from '../../ontology/objects/model';
import { useBuildIdentity } from '../shared';
import layout from '../Build.module.css';
import { c, labels, type Dossier, type Act } from './model';

type Props = { scene: Dossier; act: Act; enabled: boolean };
export function AdvanceStep({ scene, act, enabled, reason = '' }: Props & { reason?: string }) {
  const ownerConfirmation = scene.current_step === 3;
  return (
    <Button
      type="primary"
      disabled={!enabled || (ownerConfirmation && !scene.permissions.includes('scenario.manage'))}
      onClick={() =>
        act(
          'advance',
          {
            version: scene.state_version,
            next_step: scene.current_step + 1,
            confirm: ownerConfirmation,
            pending_reason: reason,
          },
          { title: c.r6_step_confirm, impact: c.r6_step_effect },
        )
      }
    >
      {ownerConfirmation ? c.r6_next_build : c.r6_next}
    </Button>
  );
}
const fields = ['goal', 'scope_in', 'scope_out', 'start_event', 'end_result', 'proposition'] as const;
const titles = {
  goal: c.r6_goal,
  scope_in: c.r6_scope_in,
  scope_out: c.r6_scope_out,
  start_event: c.r6_start_event,
  end_result: c.r6_end_result,
  proposition: c.r6_proposition,
};
export function Definition({ scene: s, act, enabled }: Props) {
  const [data, setData] = useState(Object.fromEntries(fields.map((key) => [key, s[key] || ''])));
  const [maintainer, setMaintainer] = useState(s.maintainer_user_id || '');
  const [steps, setSteps] = useState(
    s.steps.map((step) => ({
      key: step.key,
      name: step.name,
      actor: (step.actors || [])
        .map((a) => a.note)
        .filter(Boolean)
        .join('、'),
      confirmed: step.confirmed,
    })),
  );
  const person = (id: string) =>
    s.people.find((p) => p.id === id)?.display_name ||
    (s.members.find((m) => m.user_id === id)?.role &&
      labels[s.members.find((m) => m.user_id === id)!.role]) ||
    id;
  return (
    <>
      <section className={layout.card}>
        <h2>{c.r6_proposition}</h2>
        <form
          className={layout.stack}
          onSubmit={(e) => {
            e.preventDefault();
            act('save', { ...data, ...(maintainer && { maintainer_user_id: maintainer }) });
          }}
        >
          {fields.map((k) => (
            <label key={k}>
              {titles[k]}
              <Input
                value={data[k]}
                maxLength={500}
                required={k !== 'scope_out'}
                disabled={!enabled}
                onChange={(e) => setData({ ...data, [k]: e.target.value })}
              />
            </label>
          ))}
          {s.permissions.includes('scenario.manage') && (
            <label>
              {c.r6_maintainer}
              <Select
                aria-label={c.r6_maintainer}
                value={maintainer || undefined}
                onChange={setMaintainer}
                options={s.members
                  .filter((m) => m.status === 'active')
                  .map((m) => ({ value: m.user_id, label: person(m.user_id) }))}
              />
            </label>
          )}
          {enabled && <Button htmlType="submit">{c.r6_save_scope}</Button>}
        </form>
      </section>
      <section className={layout.card}>
        <h2>{c.r6_panorama}</h2>
        <form
          className={layout.stack}
          onSubmit={(e) => {
            e.preventDefault();
            act('panorama_update', { steps });
          }}
        >
          {steps.map((v, i) => (
            <div className={layout.actions} key={v.key}>
              <label>
                {c.r6_step_name} {i + 1}
                <Input
                  value={v.name}
                  maxLength={100}
                  disabled={!enabled}
                  required
                  onChange={(e) =>
                    setSteps(steps.map((a, j) => (i === j ? { ...a, name: e.target.value } : a)))
                  }
                />
              </label>
              <label>
                {c.r6_actor}
                <Input
                  value={v.actor}
                  maxLength={160}
                  disabled={!enabled}
                  onChange={(e) =>
                    setSteps(steps.map((a, j) => (i === j ? { ...a, actor: e.target.value } : a)))
                  }
                />
              </label>
              <Checkbox
                checked={v.confirmed}
                disabled={!enabled}
                onChange={(e) =>
                  setSteps(steps.map((a, j) => (i === j ? { ...a, confirmed: e.target.checked } : a)))
                }
              >
                {c.r6_step_confirmed}
              </Checkbox>
            </div>
          ))}
          {enabled && (
            <div className={layout.actions}>
              <Button
                onClick={() =>
                  setSteps([
                    ...steps,
                    { key: 'step-' + Date.now().toString(36), name: '', actor: '', confirmed: false },
                  ])
                }
              >
                {c.r6_add_step}
              </Button>
              <Button htmlType="submit" disabled={!steps.length}>
                {c.r6_save_steps}
              </Button>
            </div>
          )}
        </form>
      </section>
    </>
  );
}
export function Problems({ scene: s, act, enabled }: Props) {
  const [id, setId] = useState<number>(),
    [title, setTitle] = useState(''),
    [keys, setKeys] = useState<string[]>([]),
    [priority, setPriority] = useState(1);
  return (
    <section className={layout.card}>
      <h2>{c.r6_step2}</h2>
      {s.problems.map((p) => (
        <article key={p.id}>
          <h3>{p.title}</h3>
          <p>
            {c.r6_priority} {p.priority} ·{' '}
            {p.step_keys.map((k) => s.steps.find((v) => v.key === k)?.name).join('、')}
          </p>
          {enabled && (
            <Button
              type="link"
              onClick={() => {
                setId(p.id);
                setTitle(p.title);
                setKeys(p.step_keys);
                setPriority(p.priority);
              }}
            >
              {c.r6_edit}
            </Button>
          )}
        </article>
      ))}
      {enabled && (
        <form
          className={layout.stack}
          onSubmit={(e) => {
            e.preventDefault();
            act('problem_save', { problem_id: id, title, step_keys: keys, priority });
          }}
        >
          <label>
            {c.r6_problem}
            <Input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label>
            {c.r6_select_step}
            <Select
              mode="multiple"
              aria-label={c.r6_select_step}
              value={keys}
              onChange={setKeys}
              options={s.steps.map((v) => ({ value: v.key, label: v.name }))}
            />
          </label>
          <label>
            {c.r6_priority}
            <InputNumber
              aria-label={c.r6_priority}
              min={1}
              max={10}
              value={priority}
              onChange={(n) => setPriority(n || 1)}
            />
          </label>
          <Button htmlType="submit" disabled={!keys.length}>
            {c.r6_save_problem}
          </Button>
        </form>
      )}
    </section>
  );
}
export function Usages({ scene: s, act, enabled }: Props) {
  const [id, setId] = useState<number>(),
    [pids, setPids] = useState<number[]>([]),
    [q, setQ] = useState(''),
    [kind, setKind] = useState('check'),
    [answer, setAnswer] = useState(''),
    [human, setHuman] = useState('');
  return (
    <section className={layout.card}>
      <h2>{c.r6_step3}</h2>
      {s.usages.map((v) => (
        <article key={v.id}>
          <h3>{v.question}</h3>
          <p>
            {labels[v.usage_type]} · {v.acceptance.text}
          </p>
          <p>
            {c.r6_decision} · {v.human_decisions.join('、')}
          </p>
          {enabled && (
            <Button
              type="link"
              onClick={() => {
                setId(v.id);
                setPids(v.problem_ids);
                setQ(v.question);
                setKind(v.usage_type);
                setHuman(v.human_decisions.join('、'));
                setAnswer(v.acceptance.text);
              }}
            >
              {c.r6_edit}
            </Button>
          )}
        </article>
      ))}
      {enabled && (
        <form
          className={layout.stack}
          onSubmit={(e) => {
            e.preventDefault();
            act('usage_save', {
              usage_id: id,
              problem_ids: pids,
              question: q,
              usage_type: kind,
              acceptance: answer,
              human_decisions: human,
            });
          }}
        >
          <label>
            {c.r6_select_problem}
            <Select
              aria-label={c.r6_select_problem}
              mode="multiple"
              value={pids}
              onChange={setPids}
              options={s.problems.map((p) => ({ value: p.id, label: p.title }))}
            />
          </label>
          <label>
            {c.r6_usage}
            <Input required maxLength={500} value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
          <label>
            {c.r6_usage_type}
            <Select
              aria-label={c.r6_usage_type}
              value={kind}
              onChange={setKind}
              options={['basis', 'check', 'compute', 'advise'].map((v) => ({ value: v, label: labels[v] }))}
            />
          </label>
          <label>
            {c.r6_standard}
            <Input required maxLength={500} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          </label>
          <label>
            {c.r6_decision}
            <Input required maxLength={500} value={human} onChange={(e) => setHuman(e.target.value)} />
          </label>
          <Button htmlType="submit" disabled={!pids.length}>
            {c.r6_save_usage}
          </Button>
        </form>
      )}
    </section>
  );
}
export function References({ scene: s, act, enabled }: Props) {
  const { canRead } = useBuildIdentity();
  const [q, setQ] = useState(''),
    [id, setId] = useState<string>();
  const catalog = useRead<{ items: { id: string; title: string }[] }>(
    'element.list',
    { q, page: 1, page_size: 25 },
    !!q,
  );
  return (
    <section className={layout.card}>
      <h2>{c.r6_references}</h2>
      <ul>
        {s.refs.map((v) => (
          <li key={v.id}>
            {canRead || v.status === 'published' ? (
              <Link to={'/ontology/elements/' + encodeURIComponent(v.id)}>{v.title}</Link>
            ) : (
              v.title
            )}
          </li>
        ))}
      </ul>
      {!s.refs.length && <p>{c.r6_ref_empty}</p>}
      {enabled && (
        <div className={layout.stack}>
          <Input.Search aria-label={c.r6_find_ref} placeholder={c.r6_find_ref} onSearch={setQ} />
          <Select
            placeholder={c.r6_select}
            aria-label={c.r6_references}
            value={id}
            onChange={setId}
            options={(catalog.data?.items || []).map((v) => ({ value: v.id, label: v.title }))}
          />
          <Button disabled={!id} onClick={() => act('ref_add', { entity_id: id })}>
            {c.r6_add_ref}
          </Button>
          <Link to="/build/intake">{c.r6_upload_doc}</Link>
          <Link to="/build/ledgers">{c.r6_upload_ledger}</Link>
        </div>
      )}
    </section>
  );
}
export function Pending({ scene: s, act, enabled }: Props) {
  const [text, setText] = useState(''),
    [id, setId] = useState<number>(),
    [resolution, setResolution] = useState('');
  return (
    <section className={layout.card}>
      <FoldRow title={c.r6_open_item} summary={s.open_items.length}>
        {s.open_items.map((item) => (
          <article key={item.id}>
            <h3>{item.description}</h3>
            <p>
              {labels[item.status]} {item.resolution}
            </p>
            {enabled && item.status === 'open' && (
              <Button
                onClick={() => {
                  setId(item.id);
                  setText(item.description);
                  setResolution('');
                }}
              >
                {c.r6_resolution}
              </Button>
            )}
          </article>
        ))}
        {enabled && (
          <form
            className={layout.stack}
            onSubmit={(e) => {
              e.preventDefault();
              act('open_item_save', {
                item_id: id,
                description: text,
                ...(id && { status: 'resolved', resolution }),
              });
            }}
          >
            <label>
              {c.r6_open_item}
              <Input required maxLength={500} value={text} onChange={(e) => setText(e.target.value)} />
            </label>
            {id && (
              <label>
                {c.r6_resolution}
                <Input
                  required
                  maxLength={500}
                  value={resolution}
                  onChange={(e) => setResolution(e.target.value)}
                />
              </label>
            )}
            <Button htmlType="submit">{id ? c.r6_resolved : c.r6_save_item}</Button>
          </form>
        )}
      </FoldRow>
    </section>
  );
}
