import { Alert, Button, Input, Steps } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { Link, useParams, useLocation } from 'react-router-dom';
import { Guide } from './Guidance';
import { isReadingRole } from '../../../app/navigation';
import { useSessionStore } from '../../../state/session';
import { registerWorkspaceGuard } from '../../../state/workspace-guard';
import { ConfirmCard, PageHeader, PageLayout } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import { invoke, useRead } from '../../ontology/objects/model';
import { useBuildIdentity, useLifetime } from '../shared';
import s from '../Build.module.css';
import { c, stepNames, labels, type Dossier, type Act } from './model';
import { Definition, Problems, Usages, References, Pending } from './StepForms';
import { Members, Delivery, Tasks } from './PeopleAndDelivery';
type Proposal = { name: string; body: Record<string, unknown>; title: string; impact: string };
function Studio({ id }: { id: string }) {
  const data = useRead<Dossier>('scenario.get', { scenario_id: id }),
    life = useLifetime();
  const [step, setStep] = useState<number>(),
    [pending, setPending] = useState<Proposal>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [notice, setNotice] = useState(''),
    [pendingReason, setReason] = useState('');
  const reader = useSessionStore((s) => isReadingRole(s.session?.user.role));
  const dirty = useRef(false);
  useEffect(() => registerWorkspaceGuard(() => dirty.current), []);
  const scene = data.data;
  const guided = useLocation().pathname.endsWith('/guide');
  async function save(name: string, body: Record<string, unknown>) {
    if (!scene || busy) return false;
    const signal = life.current?.signal;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await invoke('scenario.' + name, { scenario_id: id, version: scene.state_version, ...body }, signal);
      if (!signal?.aborted) {
        dirty.current = false;
        setPending(undefined);
        setNotice(c.r6_saved);
        if (name === 'advance') {
          setStep(undefined);
          setReason('');
        }
        await data.refetch();
        return true;
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
    return false;
  }
  const act: Act = (name, body, approval) => {
    if (approval) setPending({ name, body, ...approval });
    else return save(name, body);
  };
  const active = step || scene?.current_step || 1;
  const enabled = Boolean(scene?.permissions.includes('scenario.build')) && !busy;
  const props = scene ? { scene, enabled, act } : null;
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={scene?.title || c.r6_scenes}
          note={
            !reader && scene?.membership && scene.project_id ? (
              <Link to={'/projects/' + encodeURIComponent(scene.project_id)}>{c.r6_historical_projects}</Link>
            ) : undefined
          }
          lead={scene?.proposition}
          extra={
            scene?.membership && (
              <Link to={'/build/scenarios/' + encodeURIComponent(id) + (guided ? '' : '/guide')}>
                {guided ? c.r8_structured : c.r8_guide}
              </Link>
            )
          }
          back={{ href: '/build/scenarios', label: c.r6_scenes }}
        />
      }
    >
      {data.error || !scene ? (
        <ResourceState error={data.error?.message} reload={() => void data.refetch()} />
      ) : !scene.membership ? (
        <p>
          {c.r6_no_membership} · {labels[scene.lifecycle]}
        </p>
      ) : (
        props && (
          <>
            {error && <Alert role="alert" type="error" title={error} />}
            {notice && <Alert role="status" type="success" title={notice} />}
            {guided && (
              <Guide key={scene.id} scene={scene} act={act} busy={busy} refreshScene={data.refetch} />
            )}
            {!guided && (
              <>
                <section className={s.card}>
                  <p>
                    {labels[scene.lifecycle]} · {c.r6_working} · {stepNames[scene.current_step - 1]}
                  </p>
                  <Steps
                    responsive
                    current={active - 1}
                    onChange={(i) => setStep(i + 1)}
                    items={stepNames.map((title) => ({ title }))}
                  />
                </section>
                <div
                  className={s.stack}
                  key={scene.state_version + ':' + active}
                  onChange={() => {
                    dirty.current = true;
                  }}
                >
                  {active === 1 && <Definition {...props} />} {active === 2 && <Problems {...props} />}{' '}
                  {active === 3 && <Usages {...props} />}
                  {active === 4 && <References {...props} />} {active === 5 && <Delivery {...props} />}
                  <Pending {...props} />
                  <Tasks {...props} />
                  <Members scene={scene} act={act} />
                </div>
                {enabled && active === scene.current_step && active < 5 && (
                  <section className={s.card}>
                    <div className={s.stack}>
                      <label>
                        {c.r6_pending_reason}
                        <Input
                          value={pendingReason}
                          maxLength={500}
                          onChange={(e) => setReason(e.target.value)}
                        />
                      </label>
                      <Button
                        type="primary"
                        disabled={active === 3 && !scene.permissions.includes('scenario.manage')}
                        onClick={() =>
                          act(
                            'advance',
                            { next_step: active + 1, confirm: active === 3, pending_reason: pendingReason },
                            { title: c.r6_step_confirm, impact: c.r6_step_effect },
                          )
                        }
                      >
                        {active === 3 ? c.r6_next_build : c.r6_next}
                      </Button>
                    </div>
                  </section>
                )}
              </>
            )}
            {pending && (
              <ConfirmCard
                level="L2"
                summary={pending.title}
                confirmLabel={c.r6_confirm_action}
                impact={pending.impact}
                busy={busy}
                onConfirm={() => void save(pending.name, pending.body)}
                onCancel={() => setPending(undefined)}
              />
            )}
          </>
        )
      )}
    </PageLayout>
  );
}
export default function ScenePage() {
  const { id = '' } = useParams();
  const { key } = useBuildIdentity();
  return <Studio key={key + id} id={id} />;
}
