import { ManualAssetCreate } from '../../ontology/ManualAssetCreate';
import { Button, Input, Select } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { GuideAnswer, type GuideQuestion } from './GuideAnswer';
import { terms } from '../../../i18n/zh-CN';
import { useSessionStore } from '../../../state/session';
import { invoke, useRead } from '../../ontology/objects/model';
import { ResourceState } from '../../admin/shared';
import { c, stepNames, type Act, type Dossier } from './model';
import s from '../Build.module.css';

export type Ask = {
  id: string;
  scenario_id: string;
  scenario_title: string;
  status: string;
  assignee_id: string;
  asker_id: string;
  due_at: string;
  overdue: boolean;
  reminded_at?: string;
  items: {
    id: number;
    question: string;
    why: string;
    status: string;
    statement_id?: string;
    options: string[];
  }[];
};
type Requirement = {
  id: number | null;
  title: string;
  kind: string;
  status: string;
  usage_ids: number[];
  core: boolean;
  entity_id?: string | null;
  entity_title?: string | null;
  can_create_draft: boolean;
  fill_plan?: string;
};
const phrases: Record<string, string> = {
  draft: c.r8_draft,
  open: c.r6_open,
  partly: c.r8_partly,
  answered: c.r8_answered,
  withdrawn: c.r8_retracted,
  expired: c.r8_overdue,
  missing: c.r8_missing,
  reuse: c.r8_reuse,
  excluded: c.r8_excluded,
  verify: c.r8_verify,
  drafting: terms.statuses.requirement.drafting,
};
export function AskInbox() {
  const session = useSessionStore((v) => v.session);
  const data = useRead<{ items: Ask[] }>(
    'scenario.ask_inbox',
    {},
    Boolean(session && !session.workspace.readonly),
  );
  if (!data.data?.items.length) return null;
  return (
    <section className={s.card}>
      <h2>{c.r8_inbox}</h2>
      <ul>
        {data.data.items.map((item) => (
          <li key={item.id}>
            <Link
              to={
                '/build/scenarios/' +
                encodeURIComponent(item.scenario_id) +
                '/guide#ask-' +
                encodeURIComponent(item.id)
              }
            >
              {item.scenario_title} · {item.items[0]?.question}
            </Link>
            {' · '}
            {item.due_at.slice(0, 10)} {item.overdue ? c.r8_overdue : item.reminded_at ? c.r8_due_soon : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
function Consultation({ item, scene, act, me }: { item: Ask; scene: Dossier; act: Act; me: string }) {
  const [text, setText] = useState(''),
    [target, setTarget] = useState(''),
    [date, setDate] = useState('');
  const recipient = scene.active_members.find((m) => m.id === item.assignee_id);
  const open = ['open', 'partly', 'expired'].includes(item.status);
  const confirm = (title: string) => ({ title, impact: c.r8_ask_effect });
  return (
    <article id={'ask-' + item.id}>
      <h3>{item.items[0]?.question}</h3>
      {recipient && (
        <p>
          {c.r8_ask_who} · {recipient.label}
        </p>
      )}
      <p>
        {phrases[item.status] || item.status} · {c.r8_due} {item.due_at.slice(0, 10)}
      </p>
      {item.items.map((q) => (
        <div className={s.stack} key={q.id}>
          <p>
            {q.question} · {q.why}
          </p>
          {open && me === item.assignee_id && q.status === 'open' && (
            <>
              <label>
                {c.r8_answer}
                {q.options.length ? (
                  <Select
                    aria-label={c.r8_answer}
                    value={text || undefined}
                    onChange={setText}
                    options={q.options.map((value) => ({ value, label: value }))}
                  />
                ) : (
                  <Input.TextArea
                    rows={2}
                    maxLength={2000}
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                  />
                )}
              </label>
              <div className={s.actions}>
                <Button
                  disabled={!text.trim()}
                  onClick={() =>
                    act('ask_answer', { ask_id: item.id, item_id: q.id, text }, confirm(c.r8_reply))
                  }
                >
                  {c.r8_reply}
                </Button>
                <Button
                  onClick={() =>
                    act(
                      'ask_answer',
                      { ask_id: item.id, item_id: q.id, text: c.r8_unsure, unclear: true },
                      confirm(c.r8_unsure),
                    )
                  }
                >
                  {c.r8_unsure}
                </Button>
              </div>
            </>
          )}
        </div>
      ))}
      {item.status === 'draft' && me === item.asker_id && (
        <Button onClick={() => act('ask_send', { ask_id: item.id }, confirm(c.r8_send))}>{c.r8_send}</Button>
      )}
      {open && (
        <div className={s.actions}>
          {me === item.assignee_id && (
            <>
              <Select
                aria-label={c.r8_forward_to}
                value={target || undefined}
                onChange={setTarget}
                placeholder={c.r8_forward_to}
                showSearch
                optionFilterProp="label"
                options={scene.active_members
                  .filter((m) => m.id !== me && m.id !== item.asker_id)
                  .map((m) => ({ value: m.id, label: m.label }))}
              />
              <Button
                disabled={!target}
                onClick={() => act('ask_forward', { ask_id: item.id, target }, confirm(c.r8_forward))}
              >
                {c.r8_forward}
              </Button>
            </>
          )}
          {me === item.asker_id && (
            <>
              <input
                type="date"
                aria-label={c.r8_extend}
                value={date}
                onChange={(e) => setDate(e.target.value)}
              />
              <Button
                disabled={!date}
                onClick={() => act('ask_extend', { ask_id: item.id, date }, confirm(c.r8_extend))}
              >
                {c.r8_extend}
              </Button>
              <Button onClick={() => act('ask_withdraw', { ask_id: item.id }, confirm(c.r8_retract))}>
                {c.r8_retract}
              </Button>
            </>
          )}
        </div>
      )}
    </article>
  );
}
function GuideMaterial({
  scene,
  value,
  onChange,
}: {
  scene: Dossier;
  value: string;
  onChange: (id: string) => void;
}) {
  const [q, setQ] = useState('');
  const [chosen, setChosen] = useState<{ value: string; label: string }>();
  const found = useRead<{ items: { id: string; title: string; kind: string }[] }>(
    'element.list',
    { q, page: 1, page_size: 25 },
    Boolean(q.trim()),
  );
  const options = new Map<string, string>();
  for (const item of [...scene.refs, ...(q.trim() ? found.data?.items || [] : [])]) {
    if (['material', 'knowledge', 'data', 'dataset', 'rule'].includes(item.kind))
      options.set(item.id, item.title);
  }
  if (chosen && chosen.value === value) options.set(chosen.value, chosen.label);
  return (
    <label className={s.field}>
      {terms.readerIntake.guideMaterial}
      <Select
        showSearch
        allowClear
        aria-label={terms.readerIntake.guideMaterial}
        value={value || undefined}
        onSearch={setQ}
        filterOption={(input, option) => Boolean(option?.label.includes(input) || option?.value === input)}
        options={Array.from(options, ([id, title]) => ({ value: id, label: title }))}
        onChange={(id) => {
          onChange(id || '');
          setChosen(id ? { value: id, label: options.get(id) || id } : undefined);
          setQ('');
        }}
      />
    </label>
  );
}

export function Guide({
  scene,
  act,
  busy,
  refreshScene,
}: {
  scene: Dossier;
  act: Act;
  busy: boolean;
  refreshScene: () => Promise<unknown>;
}) {
  const me = useSessionStore((v) => v.session?.user.id) || '';
  const query = useRead<GuideQuestion>(
    'scenario.guide',
    { scenario_id: scene.id },
    true,
    scene.state_version,
  );
  const gaps = useRead<{ version: number; items: Requirement[] }>(
    'scenario.gap_analyze',
    { scenario_id: scene.id },
    true,
    scene.state_version,
  );
  const gate = useRead<{ passed: boolean; checks: { key: string; label: string; passed: boolean }[] }>(
    'scenario.merge_check',
    { scenario_id: scene.id },
    true,
    scene.state_version,
  );
  const [text, setText] = useState(''),
    [material, setMaterial] = useState(''),
    [person, setPerson] = useState(''),
    [question, setQuestion] = useState(''),
    [why, setWhy] = useState(''),
    [summary, setSummary] = useState('');
  const { hash } = useLocation();
  const hasLinkedAsk = scene.asks.some((ask) => hash === '#ask-' + ask.id);
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash, scene.id, hasLinkedAsk]);
  const contributor = scene.permissions.includes('scenario.contribute');
  const gapMap = gaps.data;
  function clearSubmitted() {
    setText((current) => (current === text ? '' : current));
    setMaterial((current) => (current === material ? '' : current));
  }
  const answerField = query.data?.version === scene.state_version ? query.data.answer_field : null;
  async function record(field?: string) {
    const saved = await act('guide_record', {
      text,
      ...(material && { entity_id: material }),
      ...(field && { answer_field: field }),
    });
    if (saved) clearSubmitted();
  }
  return (
    <>
      <section className={s.card}>
        <h2>{c.r8_guide}</h2>
        {query.data ? (
          <>
            <p>
              {terms.readerIntake.sceneStep
                .replace('{step}', String(query.data.step))
                .replace('{name}', stepNames[query.data.step - 1])}
            </p>
            <h3>{query.data.question}</h3>
            {query.data.step === 1 && scene.steps.length > 0 && (
              <details>
                <summary>
                  {terms.readerIntake.guideStepCount.replace('{count}', String(scene.steps.length))}
                </summary>
                <ol>
                  {scene.steps.map((step) => (
                    <li key={step.key}>
                      {[step.name, ...(step.actors || []).flatMap((a) => a.note || [])].join(' · ')}
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </>
        ) : (
          <ResourceState error={query.error?.message} reload={() => void query.refetch()} />
        )}
        {contributor && (
          <div className={s.stack}>
            <label>
              {c.r8_narrative}
              <Input.TextArea
                disabled={busy}
                maxLength={4000}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </label>
            <GuideMaterial scene={scene} value={material} onChange={setMaterial} />
            {query.data && (
              <GuideAnswer
                key={query.data.version}
                question={query.data}
                scene={scene}
                text={text}
                material={material}
                busy={busy}
                act={act}
                onSaved={clearSubmitted}
              />
            )}
            <div className={s.actions}>
              {answerField && (
                <Button
                  type="primary"
                  disabled={busy || !text.trim() || text.trim().length > 500}
                  onClick={() => void record(answerField)}
                >
                  {c.r12_answer_guide_question}
                </Button>
              )}
              <Button
                type={answerField || scene.permissions.includes('scenario.build') ? 'default' : 'primary'}
                disabled={busy || !text.trim()}
                onClick={() => void record()}
              >
                {c.r8_save_original}
              </Button>
              {scene.permissions.includes('agent.scenario.use') && (
                <Link to={'/build/scenarios/' + encodeURIComponent(scene.id) + '/assistant'}>
                  {c.r8_scene_assistant}
                </Link>
              )}
              <Link to={'/build/scenarios/' + encodeURIComponent(scene.id)}>{c.r8_structured}</Link>
            </div>
          </div>
        )}
        {scene.decisions
          .filter((d) => !d.is_decision)
          .map((d) => (
            <OriginalStatement key={d.id} item={d} owner={d.speaker_id === me} act={act} />
          ))}
      </section>
      <section className={s.card} id="consultations">
        <h2>{c.r8_asks}</h2>
        {contributor && (
          <div className={s.stack}>
            <label>
              {c.r8_ask_who}
              <Select
                aria-label={c.r8_ask_who}
                value={person || undefined}
                onChange={setPerson}
                showSearch
                optionFilterProp="label"
                options={scene.active_members
                  .filter((m) => m.id !== me)
                  .map((m) => ({ value: m.id, label: m.label }))}
              />
            </label>
            <label>
              {c.r8_question}
              <Input value={question} onChange={(e) => setQuestion(e.target.value)} />
            </label>
            <label>
              {c.r8_why}
              <Input value={why} onChange={(e) => setWhy(e.target.value)} />
            </label>
            <Button
              disabled={!person || !question.trim() || !why.trim()}
              onClick={() => act('ask_draft', { assignee_id: person, items: [{ question, why }] })}
            >
              {c.r8_draft_ask}
            </Button>
          </div>
        )}
        {scene.asks.map((a) => (
          <Consultation key={a.id} item={a} scene={scene} act={act} me={me} />
        ))}
      </section>
      <section className={s.card}>
        <h2>{c.r8_gaps}</h2>
        {!gapMap ? (
          <ResourceState error={gaps.error?.message} reload={() => void gaps.refetch()} />
        ) : gapMap.items.length ? (
          gapMap.items.map((r) => (
            <Gap
              key={r.id ?? 'usage-' + r.usage_ids[0]}
              item={r}
              scene={scene}
              version={gapMap.version}
              act={act}
              refreshScene={refreshScene}
            />
          ))
        ) : (
          <p>{c.r8_no_gaps}</p>
        )}
      </section>
      <section className={s.card}>
        <h2>{c.r8_merge}</h2>
        {gate.data ? (
          <>
            <ul>
              {gate.data.checks.map((x) => (
                <li key={x.key}>
                  {x.label} · {x.passed ? c.r8_pass : c.r8_wait}
                </li>
              ))}
            </ul>
            {scene.membership === 'owner' && (
              <div className={s.stack}>
                <label>
                  {c.r8_merge_note}
                  <Input value={summary} onChange={(e) => setSummary(e.target.value)} />
                </label>
                <Button
                  disabled={!gate.data.passed || !summary.trim() || scene.lifecycle === 'merging'}
                  onClick={() =>
                    act('merge_submit', { summary }, { title: c.r8_merge, impact: c.r8_merge_effect })
                  }
                >
                  {c.r8_request_merge}
                </Button>
                {scene.lifecycle === 'merging' && (
                  <Button
                    disabled={!summary.trim()}
                    onClick={() =>
                      act('merge_reopen', { summary }, { title: c.r8_reopen, impact: c.r8_reopen_effect })
                    }
                  >
                    {c.r8_reopen}
                  </Button>
                )}
              </div>
            )}
          </>
        ) : (
          <ResourceState error={gate.error?.message} reload={() => void gate.refetch()} />
        )}
      </section>
    </>
  );
}
function OriginalStatement({
  item,
  owner,
  act,
}: {
  item: Dossier['decisions'][number];
  owner: boolean;
  act: Act;
}) {
  const [reason, setReason] = useState('');
  return (
    <blockquote>
      <p>{item.text}</p>
      <small>
        {item.speaker_label} {item.withdrawn_at ? c.r8_retracted : ''}
      </small>
      {owner && !item.withdrawn_at && (
        <details>
          <summary>{c.r8_retract}</summary>
          <label className={s.field}>
            {c.r8_retract_reason}
            <Input value={reason} onChange={(event) => setReason(event.target.value)} />
          </label>
          <Button
            disabled={!reason.trim()}
            onClick={() =>
              act(
                'statement_withdraw',
                { statement_id: item.id, reason },
                { title: c.r8_retract, impact: c.r8_retract_effect },
              )
            }
          >
            {c.r8_retract}
          </Button>
        </details>
      )}
    </blockquote>
  );
}
function Gap({
  item,
  scene,
  version,
  act,
  refreshScene,
}: {
  item: Requirement;
  scene: Dossier;
  version: number;
  act: Act;
  refreshScene: () => Promise<unknown>;
}) {
  const [status, setStatus] = useState(item.status),
    [id, setId] = useState(item.entity_id || ''),
    [reason, setReason] = useState(''),
    [plan, setPlan] = useState(item.fill_plan || 'ask');
  const plans: Record<string, string> = {
    ask: c.r8_asks,
    material: c.r8_interview,
    dataset: c.r6_ledger_hub,
    task: c.r6_task_center,
    decision: c.r8_decision,
    ai_draft: c.r8_scene_assistant,
  };
  async function createForGap(title: string, content: string, signal?: AbortSignal) {
    await invoke(
      'scenario.create_draft',
      {
        scenario_id: scene.id,
        version,
        ...(item.id === null ? { usage_id: item.usage_ids[0] } : { requirement_id: item.id }),
        kind: item.kind,
        title,
        content,
      },
      signal,
    );
    if (!signal?.aborted) await refreshScene();
  }
  return (
    <article>
      <h3>{item.title}</h3>
      <p>{phrases[item.status] || item.status}</p>
      {item.entity_title && (
        <p>
          {c.r4bl_field_refers_to} · <strong>{item.entity_title}</strong>
        </p>
      )}
      {scene.permissions.includes('scenario.build') && (
        <div className={s.stack}>
          <Select
            aria-label={c.r8_gap_status}
            value={status}
            onChange={setStatus}
            options={['missing', 'verify', 'reuse', 'drafting', 'excluded'].map((value) => ({
              value,
              label: phrases[value] || value,
            }))}
          />
          {['reuse', 'drafting'].includes(status) && (
            <Input
              aria-label={c.r8_linked}
              placeholder={c.r8_linked}
              value={id}
              onChange={(e) => setId(e.target.value)}
            />
          )}
          {status === 'excluded' && (
            <Input
              aria-label={c.r8_reason}
              placeholder={c.r8_reason}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          )}
          <Select
            aria-label={c.r8_fill}
            value={plan}
            onChange={setPlan}
            options={Object.entries(plans).map(([value, label]) => ({ value, label }))}
          />
          <div className={s.actions}>
            <Button
              onClick={() =>
                act('requirement_update', {
                  requirement_id: item.id,
                  usage_ids: item.usage_ids,
                  kind: item.kind,
                  title: item.title,
                  core: item.core,
                  status,
                  entity_id: ['reuse', 'drafting'].includes(status) ? id : null,
                  reason,
                  plan,
                })
              }
            >
              {c.r8_save_gap}
            </Button>
            {item.can_create_draft && <ManualAssetCreate kind={item.kind} createForGap={createForGap} />}
            <Link
              to={
                plan === 'ask'
                  ? '#consultations'
                  : plan === 'dataset'
                    ? '/build/ledgers'
                    : plan === 'material'
                      ? '/build/sources?tab=interviews'
                      : plan === 'ai_draft'
                        ? '/build/scenarios/' + scene.id + '/assistant'
                        : '/build/scenarios/' + scene.id
              }
            >
              {plans[plan]}
            </Link>
          </div>
        </div>
      )}
    </article>
  );
}
