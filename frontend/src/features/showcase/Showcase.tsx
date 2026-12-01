import { Alert, Button, Select, Spin } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { PageHeader, PageLayout } from '../../ui';
import { changeDemoPersona, useSessionStore } from '../../state/session';
import { ResourceState } from '../admin/shared';
import { useRead } from '../ontology/objects/model';
import styles from './Showcase.module.css';
import { EffectComparison, type Effect } from './EffectComparison';

const c = terms.labels;
const chapters = [
  [c.r11_heading_1, c.r11_lead_1],
  [c.r11_heading_2, c.r11_lead_2],
  [c.r11_heading_3, c.r11_lead_3],
  [c.r11_heading_4, c.r11_lead_4],
  [c.r11_heading_5, c.r11_lead_5],
  [c.r11_heading_6, c.r11_lead_6],
  [c.r11_heading_7, c.r11_lead_7],
];
type Scene = {
  id: string;
  tenant: string;
  institution: string;
  title: string;
  steps: number;
  release: string;
  problems?: number;
  usages?: number;
  acceptances?: number;
};
type Fact = {
  entity: string;
  tenant: string;
  outcome: string;
  actual: string | number;
  result: string;
  question: string;
};
type Tour = {
  effect?: Effect | null;
  active: boolean;
  institution: string;
  as_of: string;
  organizations: { id: string; name: string }[];
  published: number;
  core: number;
  uses: number;
  scenes: Scene[];
  questions: Fact[];
  conflicts: { kind: string; status: string; n: number }[];
  domains: number;
  reused: number;
  concentration: number | null;
  financing_overlap: number | null;
};
const kinds: Record<string, string> = {
  HOMONYM: c.r11_conf_name,
  SYNONYM: c.r11_conf_other,
  KEY_CLASH: c.r11_conf_key,
  UNIT_DIFF: c.r11_conf_unit,
  GRAIN_DIFF: c.r11_conf_grain,
  DEFINITION_DIFF: c.r11_conf_definition,
  RULE_CONFLICT: c.r11_conf_rule,
};
const presentationSteps = [c.r11_step1, c.r11_step2, c.r11_step3, c.r11_step4, c.r11_step5];
function Metrics({ items }: { items: [string, number | string | null | undefined][] }) {
  return (
    <dl className={styles.metrics}>
      {items.map(([name, value]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{value == null ? <span>{c.r11_withheld}</span> : value}</dd>
        </div>
      ))}
    </dl>
  );
}
export default function Showcase() {
  const [params, setParams] = useSearchParams(),
    navigate = useNavigate();
  const session = useSessionStore((s) => s.session),
    isDemo = Boolean(session?.demo);
  const state = useRead<Tour>('showcase.read', {}, isDemo);
  const spaces = useRead<{ items: { tenant: string; status: string }[] }>('demo.spaces', {});
  const [error, setError] = useState(''),
    [pending, setPending] = useState(false),
    [chosen, setChosen] = useState('');
  const chapter = Math.max(1, Math.min(chapters.length, Number(params.get('chapter')) || 1)) | 0;
  const turn = useCallback(
    (i: number) => setParams({ chapter: String(Math.max(1, Math.min(chapters.length, i))) }),
    [setParams],
  );
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.defaultPrevented ||
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        (e.target instanceof HTMLElement && e.target.closest('input,textarea,select,[role=combobox]'))
      )
        return;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        turn(chapter + (e.key === 'ArrowLeft' ? -1 : 1));
      }
      if (e.key === 'Escape') navigate('/demo-space');
    }
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [chapter, turn, navigate]);
  async function open(tenant: string, path: string, persona = 'viewer') {
    if (session?.demo?.tenant_id === tenant && (persona === 'viewer' || session.demo.persona === persona)) {
      navigate(path);
      return;
    }
    setError('');
    setPending(true);
    try {
      await changeDemoPersona('enter', tenant, persona, path);
    } catch (e) {
      setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      setPending(false);
    }
  }
  const data = state.data;
  const enterable = (id: string) => spaces.data?.items.some((x) => x.tenant === id && x.status === 'ready');
  const home = () => void open('demo-hq', '/showcase?chapter=' + chapter);
  const scene = data?.scenes?.find((v) => v.id === chosen) ?? data?.scenes?.[0];
  const observed = (key: string, outcome: string) =>
    data?.questions.find((q) => q.entity === key && q.outcome === outcome && q.result === 'pass')?.actual;
  const approval = 'DEMO14-EQP-rule-approval',
    refund = 'DEMO14-CON-rule-refund';
  return (
    <PageLayout
      variant="presentation"
      className={styles.tour}
      aria-label={c.r11_tour}
      header={
        <header className={styles.top}>
          <div>
            <b>{c.r11_brand}</b>
            <span>{c.r11_tour}</span>
          </div>
          <Link to="/demo-space">{c.r11_exit}</Link>
        </header>
      }
    >
      {error && <Alert role="alert" type="error" title={error} />}
      {!isDemo ? (
        <section className={styles.intro}>
          <small>{c.r11_synthetic}</small>
          <PageHeader title={c.r11_tagline} />
          <p>{c.r11_offline_ready}</p>
          {spaces.isPending ? (
            <Spin />
          ) : enterable('demo-hq') ? (
            <Button type="primary" loading={pending} onClick={home}>
              {c.r11_enter}
            </Button>
          ) : (
            <p>{spaces.error?.message ?? c.r11_demo_empty}</p>
          )}
        </section>
      ) : !data?.active || state.error ? (
        <ResourceState error={state.error?.message} reload={() => void state.refetch()} />
      ) : (
        <>
          <section className={styles.body} key={chapter}>
            <div className={styles.meta}>
              <span>{c.r11_synthetic}</span>
              <span>
                {data.institution} · {c.r11_as_of} {data.as_of}
              </span>
            </div>
            <PageHeader title={chapters[chapter - 1][0]} />
            <p className={styles.lead}>{chapters[chapter - 1][1]}</p>
            {chapter === 1 && (
              <>
                <Metrics
                  items={[
                    [c.r11_org_count, data.organizations.length],
                    [c.r11_scene_count, data.scenes.length],
                    [c.r11_published, data.published],
                    [c.r11_use, data.uses],
                  ]}
                />
                <div className={styles.tree}>
                  <strong>
                    {c.r11_assembly} · {data.core}
                  </strong>
                  <ul>
                    {data.organizations.map((o) => (
                      <li key={o.id}>{o.name}</li>
                    ))}
                  </ul>
                </div>
                <Link to="/ontology/group">{c.r11_group_link}</Link>
              </>
            )}
            {chapter === 2 && (
              <>
                {scene ? (
                  <>
                    <Select
                      aria-label={c.r11_select_scene}
                      value={scene.id}
                      options={data.scenes.map((s) => ({
                        label: s.institution + ' · ' + s.title,
                        value: s.id,
                      }))}
                      onChange={setChosen}
                    />
                    <ol className={styles.steps}>
                      {presentationSteps.map((v) => (
                        <li key={v}>{v}</li>
                      ))}
                    </ol>
                    <Metrics
                      items={[
                        [c.r11_case_steps, scene.steps],
                        [c.r11_case_problems, scene.problems],
                        [c.r11_case_uses, scene.usages],
                        [c.r11_case_accept, scene.acceptances],
                      ]}
                    />
                    <Button
                      loading={pending}
                      onClick={() =>
                        void open(scene.tenant, '/build/scenarios/' + encodeURIComponent(scene.id), 'modeler')
                      }
                    >
                      {c.r11_scene_link}
                    </Button>
                  </>
                ) : (
                  <p>{c.r11_missing}</p>
                )}
              </>
            )}
            {chapter === 3 && (
              <>
                <Metrics
                  items={[
                    [c.r11_check, observed(approval, 'violate')],
                    [c.r11_verify, observed(approval, 'needs_review')],
                  ]}
                />
                <ul className={styles.facts}>
                  {data.questions
                    .filter((q) => q.entity === approval)
                    .map((q) => (
                      <li key={q.outcome}>
                        {q.question}
                        <strong>{q.actual}</strong>
                      </li>
                    ))}
                </ul>
                {enterable('demo-eqp') && (
                  <Button
                    loading={pending}
                    onClick={() => void open('demo-eqp', '/ontology/elements/' + approval)}
                  >
                    {c.r11_rule_link}
                  </Button>
                )}
              </>
            )}
            {chapter === 4 && (
              <>
                <Metrics
                  items={[
                    [c.r11_overdue, observed(refund, 'violate')],
                    [c.r11_verify, observed(refund, 'needs_review')],
                  ]}
                />
                <p>{c.r11_report_note}</p>
                {enterable('demo-con') && (
                  <Button loading={pending} onClick={() => void open('demo-con', '/apply/artifacts')}>
                    {c.r11_report_link}
                  </Button>
                )}
              </>
            )}
            {chapter === 5 && (
              <>
                <Metrics
                  items={[
                    [c.r11_concentration, data.concentration],
                    [c.r11_financing, data.financing_overlap],
                  ]}
                />
                <p>{c.r11_finance_fence}</p>
                <div className={styles.actions}>
                  {session?.demo?.tenant_id === 'demo-hq' ? (
                    <Button loading={pending} onClick={() => void open('demo-eqp', '/showcase?chapter=5')}>
                      {c.r11_scope_view}
                    </Button>
                  ) : (
                    <Button loading={pending} onClick={home}>
                      {c.r11_scope_group}
                    </Button>
                  )}
                  <Link to="/ontology/group">{c.r11_group_link}</Link>
                </div>
              </>
            )}
            {chapter === 6 && (
              <>
                <h2>{c.r11_govern}</h2>
                {data.conflicts.length ? (
                  <ul className={styles.facts}>
                    {data.conflicts.map((v) => (
                      <li key={v.kind + v.status}>
                        <span>
                          {kinds[v.kind] ?? v.kind} ·{' '}
                          {['resolved', 'confirmed'].includes(v.status) ? c.r11_resolved : c.r11_unknown}
                        </span>
                        <strong>{v.n}</strong>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>{c.r11_govern_empty}</p>
                )}
                <Link to="/ontology/group">{c.r11_group_link}</Link>
              </>
            )}
            {chapter === 7 && (
              <>
                <Metrics
                  items={[
                    [c.r11_reuse, data.reused],
                    [c.r11_domain_count, data.domains],
                    [
                      c.r11_issues,
                      data.questions
                        .filter((q) => q.outcome === 'violate' && q.result === 'pass')
                        .reduce((sum, q) => sum + Number(q.actual), 0),
                    ],
                    [c.r11_use, data.uses],
                  ]}
                />
                <p>{c.r11_ledger_scope}</p>
                {data.effect && <EffectComparison result={data.effect} />}
                <Link to="/apply/assistant">{c.r11_ask}</Link>
              </>
            )}
          </section>
          <footer className={styles.controls}>
            <Button disabled={chapter === 1} onClick={() => turn(chapter - 1)}>
              {c.r11_prev}
            </Button>
            <nav aria-label={c.r11_chapters}>
              {chapters.map(([title], i) => (
                <button
                  key={title}
                  aria-label={title}
                  aria-current={i + 1 === chapter ? 'step' : undefined}
                  onClick={() => turn(i + 1)}
                >
                  {i + 1}
                </button>
              ))}
            </nav>
            <Button disabled={chapter === 7} onClick={() => turn(chapter + 1)}>
              {c.r11_next}
            </Button>
          </footer>
        </>
      )}
    </PageLayout>
  );
}
