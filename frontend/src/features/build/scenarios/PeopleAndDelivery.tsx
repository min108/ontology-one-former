import { Button, Input, Select } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useSessionStore } from '../../../state/session';
import { BusinessDatePicker, FoldRow } from '../../../ui';
import s from '../Build.module.css';
import { c, labels, type Act, type Dossier } from './model';

function options(scene: Dossier) {
  return scene.active_members.map((m) => ({ value: m.id, label: m.label }));
}
export function Members({ scene, act }: { scene: Dossier; act: Act }) {
  const [user, setUser] = useState<string>(),
    [role, setRole] = useState('contributor'),
    [why, setWhy] = useState(''),
    [text, setText] = useState(''),
    [successor, setSuccessor] = useState<string>();
  const mine = useSessionStore((st) => st.session?.user.id),
    manage = scene.permissions.includes('scenario.manage');
  return (
    <section className={s.card}>
      <FoldRow title={c.r6_members} summary={scene.members.filter((m) => m.status === 'active').length}>
        <ul>
          {scene.members
            .filter((m) => m.status === 'active')
            .map((m) => (
              <li key={m.user_id}>
                {scene.active_members.find((p) => p.id === m.user_id)?.label ||
                  scene.people.find((p) => p.id === m.user_id)?.display_name}{' '}
                · {labels[m.role]}
                {manage && m.role !== 'owner' && (
                  <Button
                    type="link"
                    onClick={() =>
                      act(
                        'member_remove',
                        { user_id: m.user_id },
                        { title: c.r6_remove_member, impact: c.r6_invite_impact },
                      )
                    }
                  >
                    {c.r6_remove_member}
                  </Button>
                )}
              </li>
            ))}
        </ul>
        {manage && (
          <div className={s.stack}>
            <label>
              {c.r6_select_person}
              <Select
                showSearch
                optionFilterProp="label"
                aria-label={c.r6_select_person}
                value={user}
                onChange={setUser}
                options={scene.people.map((p) => ({ value: p.id, label: p.label }))}
              />
            </label>
            <Select
              aria-label={c.r6_my_role}
              value={role}
              onChange={setRole}
              options={['builder', 'contributor'].map((v) => ({ value: v, label: labels[v] }))}
            />
            <Button
              disabled={!user}
              onClick={() =>
                act(
                  'member_invite',
                  { user_id: user, role },
                  { title: c.r6_invite, impact: c.r6_invite_impact },
                )
              }
            >
              {c.r6_invite}
            </Button>
            <label>
              {c.r6_request_transfer}
              <Select
                aria-label={c.r6_request_transfer}
                value={successor}
                onChange={setSuccessor}
                options={options(scene).filter((o) => o.value !== mine)}
              />
            </label>
            <Button
              disabled={!successor}
              onClick={() =>
                act(
                  'owner_transfer',
                  { user_id: successor },
                  { title: c.r6_request_transfer, impact: c.r6_transfer_effect },
                )
              }
            >
              {c.r6_request_transfer}
            </Button>
            <label>
              {c.r6_decision_why}
              <Input value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} />
            </label>
            <label>
              {c.r6_decision_text}
              <Input.TextArea value={text} maxLength={500} onChange={(e) => setText(e.target.value)} />
            </label>
            <Button
              disabled={!why.trim() || !text.trim()}
              onClick={() =>
                act(
                  'decide',
                  { context: why, text },
                  { title: c.r6_save_decision, impact: c.r6_decision_impact },
                )
              }
            >
              {c.r6_save_decision}
            </Button>
          </div>
        )}
        {scene.transfer === mine && (
          <Button
            onClick={() =>
              act(
                'owner_transfer',
                { user_id: mine },
                { title: c.r6_accept_transfer, impact: c.r6_transfer_effect },
              )
            }
          >
            {c.r6_accept_transfer}
          </Button>
        )}
        {scene.decisions.map((d) => (
          <blockquote key={d.id}>
            {d.context} · {d.text} <cite>{d.speaker_label}</cite>
          </blockquote>
        ))}
      </FoldRow>
    </section>
  );
}
export function Delivery({ scene, act, enabled }: { scene: Dossier; act: Act; enabled: boolean }) {
  const [owner, setOwner] = useState<string>(),
    [title, setTitle] = useState(''),
    [due, setDue] = useState(''),
    [trial, setTrial] = useState(''),
    [limit, setLimit] = useState('');
  return (
    <>
      <section className={s.card}>
        <h2>{c.r6_followups}</h2>
        {scene.followups.map((v) => (
          <p key={v.id}>
            {v.description} · {options(scene).find((p) => p.value === v.owner_user_id)?.label} {v.due_date}
          </p>
        ))}
        {enabled && (
          <form
            className={s.stack}
            onSubmit={(e) => {
              e.preventDefault();
              act('followup_save', { title, owner_user_id: owner, due_date: due });
            }}
          >
            <label>
              {c.r6_followup}
              <Input required value={title} maxLength={500} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <label>
              {c.r6_owner}
              <Select aria-label={c.r6_owner} value={owner} onChange={setOwner} options={options(scene)} />
            </label>
            <label>
              {c.r6_due}
              <BusinessDatePicker aria-label={c.r6_due} value={due} onChange={setDue} />
            </label>
            <Button disabled={!owner} htmlType="submit">
              {c.r6_save_followup}
            </Button>
          </form>
        )}
      </section>
      <section className={s.card}>
        <h2>{c.r6_acceptance}</h2>
        {scene.acceptances.map((v) => (
          <p key={v.id}>
            {v.summary} · {v.status === 'passed' ? c.r5_cq_pass : c.r5_partial}
          </p>
        ))}
        {scene.permissions.includes('scenario.manage') && (
          <div className={s.stack}>
            <label>
              {c.r6_trial_note}
              <Input.TextArea value={trial} maxLength={500} onChange={(e) => setTrial(e.target.value)} />
            </label>
            <label>
              {c.r6_known_limit}
              <Input value={limit} maxLength={500} onChange={(e) => setLimit(e.target.value)} />
            </label>
            <Button
              disabled={!trial.trim()}
              onClick={() =>
                act(
                  'record_acceptance',
                  { trial, limitations: limit },
                  { title: c.r6_capture_acceptance, impact: c.r6_decision_impact },
                )
              }
            >
              {c.r6_capture_acceptance}
            </Button>
          </div>
        )}
      </section>
    </>
  );
}
export function Tasks({ scene, act, enabled }: { scene: Dossier; act: Act; enabled: boolean }) {
  const [kind, setKind] = useState<string>(),
    [who, setWho] = useState<string>(),
    [name, setName] = useState(''),
    [instruction, setInstruction] = useState('');
  return (
    <section className={s.card}>
      <FoldRow title={c.r6_task_center} summary={scene.tasks.length}>
        <ul>
          {scene.tasks.map((t) => (
            <li key={t.id}>
              <Link to={'/build/scenarios/' + scene.id + '/tasks/' + t.id}>{t.title}</Link>
            </li>
          ))}
        </ul>
        {enabled && ['owner', 'builder'].includes(scene.membership) && (
          <form
            className={s.stack}
            onSubmit={(e) => {
              e.preventDefault();
              act('task_create', { title: name, instruction, task_type: kind, owner_user_id: who });
            }}
          >
            <label>
              {c.r6_title}
              <Input required value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />
            </label>
            <label>
              {c.r6_task_instruction}
              <Input
                required
                value={instruction}
                maxLength={500}
                onChange={(e) => setInstruction(e.target.value)}
              />
            </label>
            <label>
              {c.r6_task_type}
              <Select
                aria-label={c.r6_task_type}
                value={kind}
                onChange={setKind}
                options={scene.task_types}
              />
            </label>
            <label>
              {c.r6_owner}
              <Select
                aria-label={c.r6_owner}
                value={who}
                onChange={setWho}
                showSearch
                optionFilterProp="label"
                options={scene.active_members
                  .filter((m) => ['owner', 'builder'].includes(m.role))
                  .map((m) => ({ value: m.id, label: m.label }))}
              />
            </label>
            <Button htmlType="submit" disabled={!who || !kind}>
              {c.r6_create_task}
            </Button>
          </form>
        )}
        <Link to={'/projects/' + scene.project_id}>{c.r6_project_entry}</Link>
      </FoldRow>
    </section>
  );
}
