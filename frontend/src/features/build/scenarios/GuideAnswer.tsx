import { Alert, Button, Input, InputNumber, Radio, Select } from 'antd';
import { useState } from 'react';
import { terms } from '../../../i18n/zh-CN';
import s from '../Build.module.css';
import { AdvanceStep } from './StepForms';
import { c, labels, type Act, type Dossier } from './model';

export type GuideQuestion = {
  question: string;
  step: number;
  version: number;
  topic: string;
  next_capability: string;
  answer_field?: string | null;
};

const words = terms.readerIntake;

type Props = {
  question: GuideQuestion;
  scene: Dossier;
  text: string;
  material: string;
  busy: boolean;
  act: Act;
  onSaved: () => void;
};

export function GuideAnswer({ question, scene, text, material, busy, act, onSaved }: Props) {
  const [actor, setActor] = useState(''),
    [keys, setKeys] = useState<string[]>([]);
  const [priority, setPriority] = useState<number | null>(null);
  const [problems, setProblems] = useState<number[]>([]),
    [kind, setKind] = useState<string>();
  const [acceptance, setAcceptance] = useState(''),
    [human, setHuman] = useState('');
  if (question.version !== scene.state_version || !scene.permissions.includes('scenario.build')) return null;
  const q = text.trim(),
    capability = question.next_capability;
  async function save(name: string, fields: Record<string, unknown>) {
    const ok = await act(name, {
      ...fields,
      version: question.version,
      from_guide: true,
      ...(material && { source_id: material }),
    });
    if (ok) onSaved();
  }
  if (capability === 'scenario.advance' && question.step <= 3) {
    return (
      <div className={s.actions}>
        <AdvanceStep scene={scene} act={act} enabled={!busy} />
      </div>
    );
  }
  if (capability === 'scenario.panorama_update') {
    const supplyingActor = question.topic === 'actor';
    const step = supplyingActor ? scene.steps.find((v) => !v.actors?.length) : undefined;
    if (supplyingActor && !step) return null;
    const limit = supplyingActor ? 160 : 100;
    return (
      <>
        {!supplyingActor && (
          <label>
            {c.r6_actor}
            <Input
              aria-label={c.r6_actor}
              disabled={busy}
              value={actor}
              maxLength={160}
              placeholder={words.guideActorHint}
              onChange={(e) => setActor(e.target.value)}
            />
          </label>
        )}
        {q.length > limit && (
          <Alert type="info" title={supplyingActor ? words.guideActorLimit : words.guideStepLimit} />
        )}
        <div className={s.actions}>
          <Button
            type="primary"
            disabled={busy || !q || q.length > limit}
            onClick={() =>
              void save('panorama_update', {
                mode: supplyingActor ? 'fill_actor' : 'append',
                steps: [
                  step
                    ? { key: step.key, name: step.name, actor: q }
                    : {
                        key: 'step-' + crypto.getRandomValues(new Uint32Array(2)).join('-'),
                        name: q,
                        actor: actor.trim(),
                      },
                ],
              })
            }
          >
            {supplyingActor ? words.saveGuideActor : words.saveGuideStep}
          </Button>
        </div>
      </>
    );
  }
  if (capability === 'scenario.problem_save') {
    return (
      <>
        <label className={s.field}>
          {c.r6_select_step}
          <Select
            mode="multiple"
            aria-label={c.r6_select_step}
            disabled={busy}
            value={keys}
            onChange={setKeys}
            options={scene.steps.map((v) => ({ value: v.key, label: v.name }))}
          />
        </label>
        <label>
          {c.r6_priority}
          <InputNumber
            disabled={busy}
            aria-label={c.r6_priority}
            min={1}
            max={10}
            value={priority}
            onChange={setPriority}
          />
        </label>
        {q.length > 500 && <Alert type="info" title={words.guideAnswerLimit} />}
        <div className={s.actions}>
          <Button
            type="primary"
            disabled={busy || !q || q.length > 500 || !keys.length || !priority}
            onClick={() => void save('problem_save', { title: q, step_keys: keys, priority })}
          >
            {c.r6_save_problem}
          </Button>
        </div>
      </>
    );
  }
  if (capability === 'scenario.usage_save') {
    return (
      <>
        <label className={s.field}>
          {c.r6_select_problem}
          <Select
            mode="multiple"
            aria-label={c.r6_select_problem}
            disabled={busy}
            value={problems}
            onChange={setProblems}
            options={scene.problems
              .filter((v) => v.status === 'active')
              .map((v) => ({ value: v.id, label: v.title }))}
          />
        </label>
        <div className={s.field}>
          <span>{c.r6_usage_type}</span>
          <Radio.Group
            aria-label={c.r6_usage_type}
            disabled={busy}
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            options={['basis', 'check', 'compute', 'advise'].map((v) => ({ value: v, label: labels[v] }))}
          />
        </div>
        <label>
          {c.r6_standard}
          <Input
            disabled={busy}
            maxLength={500}
            value={acceptance}
            onChange={(e) => setAcceptance(e.target.value)}
          />
        </label>
        <label>
          {c.r6_decision}
          <Input disabled={busy} maxLength={500} value={human} onChange={(e) => setHuman(e.target.value)} />
        </label>
        {q.length > 500 && <Alert type="info" title={words.guideAnswerLimit} />}
        <div className={s.actions}>
          <Button
            type="primary"
            disabled={
              busy || !q || q.length > 500 || !problems.length || !kind || !acceptance.trim() || !human.trim()
            }
            onClick={() =>
              void save('usage_save', {
                problem_ids: problems,
                question: q,
                usage_type: kind,
                acceptance: acceptance.trim(),
                human_decisions: human.trim(),
                ...(material && { evidence_ids: [material] }),
              })
            }
          >
            {c.r6_save_usage}
          </Button>
        </div>
      </>
    );
  }
  return null;
}
