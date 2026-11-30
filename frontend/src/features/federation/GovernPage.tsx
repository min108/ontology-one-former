import { useState } from 'react';
import { Alert, Button, Checkbox, Empty, Input, InputNumber, Popconfirm, Select, Timeline } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../ui';
import { useSessionStore } from '../../state/session';
import { useBuildIdentity } from '../build/shared';
import { useWorkAction } from '../build/workbenches/shared';
import { ResourceState } from '../admin/shared';
import { invoke } from '../ontology/objects/model';
import { f, levels, names, type Work, type File } from './model';
import { Standards } from './Standards';
import s from '../build/Build.module.css';

function Decisions({
  file,
  own,
  act,
  busy,
}: {
  file: File;
  own: boolean;
  act: (id: string, body: object) => void;
  busy: boolean;
}) {
  const [edits, setEdits] = useState<Record<string, string>>({});
  const edit = (id: string, value: string) => setEdits((prev) => ({ ...prev, [id]: value }));
  return (
    <>
      {file.alignments.map((a) => (
        <section key={a.id} className={s.card}>
          <h3>
            {a.title || a.entity_id} → {a.group_element_key}
          </h3>
          <p>
            {a.reason} · {names(a.status)}
          </p>
          {file.stage === 'checking' && own && (
            <div className={s.stack}>
              <label>
                {f.relation}
                <Select
                  aria-label={f.relation}
                  value={edits[a.id] || a.relation}
                  options={['exact', 'close', 'broader', 'narrower', 'related', 'none'].map((v) => ({
                    value: v,
                    label: names(v),
                  }))}
                  onChange={(v) => edit(a.id, v)}
                />
              </label>
              <label>
                {f.difference}
                <Input
                  value={edits[a.id + 'note'] || ''}
                  onChange={(e) => edit(a.id + 'note', e.target.value)}
                />
              </label>
              <label>
                {f.factor}
                <InputNumber
                  min={0.000000001}
                  value={Number(edits[a.id + 'factor'] || 1)}
                  onChange={(v) => edit(a.id + 'factor', String(v ?? 1))}
                />
              </label>
              <label>
                {f.propertyMap}
                <Input.TextArea
                  value={edits[a.id + 'map'] || ''}
                  onChange={(e) => edit(a.id + 'map', e.target.value)}
                />
              </label>
              <Button
                disabled={busy}
                onClick={() =>
                  act('alignment.accept', {
                    alignment_id: a.id,
                    relation: edits[a.id] || a.relation,
                    difference: edits[a.id + 'note'] || '',
                    unit_factor: Number(edits[a.id + 'factor'] || 1),
                    property_map: Object.fromEntries(
                      (edits[a.id + 'map'] || '')
                        .split('\n')
                        .filter((v) => v.includes('='))
                        .map((v) => v.split('=').map((k) => k.trim())),
                    ),
                  })
                }
              >
                {f.accept}
              </Button>
            </div>
          )}
        </section>
      ))}
      {file.conflicts.map((v) => (
        <section key={v.id} className={s.card}>
          <h3>{names(v.type)}</h3>
          <p>
            {v.refs.local} · {v.refs.target_title}
          </p>
          <p>{v.description}</p>
          {own && file.stage === 'checking' ? (
            <div className={s.toolbar}>
              <Select
                aria-label={f.conflicts}
                value={edits[v.id] || v.resolution || 'map_local'}
                options={['adopt_group', 'map_local', 'propose_group', 'exception'].map((k) => ({
                  value: k,
                  label: names(k),
                }))}
                onChange={(k) => edit(v.id, k)}
              />
              <label>
                {f.factor}
                <InputNumber
                  min={0.000000001}
                  value={Number(edits[v.id + 'factor'] || 1)}
                  onChange={(n) => edit(v.id + 'factor', String(n ?? 1))}
                />
              </label>
              <Button
                disabled={busy}
                onClick={() =>
                  act('conflict.propose', {
                    conflict_id: v.id,
                    resolution: edits[v.id] || v.resolution || 'map_local',
                    unit_factor: Number(edits[v.id + 'factor'] || 1),
                  })
                }
              >
                {f.propose}
              </Button>
            </div>
          ) : (
            <p>{names(v.resolution || v.status)}</p>
          )}
        </section>
      ))}
    </>
  );
}
export default function GovernPage() {
  const { key, canEdit } = useBuildIdentity(),
    session = useSessionStore((x) => x.session),
    action = useWorkAction();
  const [params, setParams] = useSearchParams(),
    bid = params.get('batch') || '';
  const [picks, setPicks] = useState<string[]>([]),
    [sensitive, setSensitive] = useState<string[]>([]),
    [reason, setReason] = useState(''),
    [note, setNote] = useState(''),
    [part, setPart] = useState(''),
    [level, setLevel] = useState(1);
  const work = useQuery({
    queryKey: ['fed-workspace', key],
    queryFn: ({ signal }) => invoke<Work>('fedmodule.workspace', {}, signal),
    retry: false,
  });
  const details = useQuery({
    queryKey: ['fed-batch', key, bid],
    queryFn: ({ signal }) => invoke<File>('alignment.suggest', { batch_id: bid }, signal),
    enabled: !!bid,
    retry: false,
  });
  const state = work.data,
    file = details.data,
    own = file?.tenant_id === session?.workspace.tenant_id,
    ready = !!reason.trim() && !action.busy;
  async function refresh(data: { id?: string; batch_id?: string; stage?: string; status?: string }) {
    setNote(names(data.stage || data.status || 'saved'));
    await work.refetch();
    if (data.batch_id && data.batch_id !== bid) setParams({ batch: data.batch_id });
    else if (bid) await details.refetch();
  }
  function act(id: string, body: object) {
    if (!ready || !file) return;
    void action.run(id, { batch_id: bid, revision: file.revision, reason: reason.trim(), ...body }, refresh);
  }
  const button = (title: string, fn: () => void, disabled = false) => (
    <Popconfirm title={title + '？'} onConfirm={fn} okText={title}>
      <Button disabled={!ready || disabled}>{title}</Button>
    </Popconfirm>
  );
  return (
    <PageLayout
      header={
        <PageHeader title={f.govern} lead={f.governLead} extra={<Link to="/group">{f.navigate}</Link>} />
      }
      variant="workbench"
    >
      <div className={s.stack}>
        {(!state || work.error) && (
          <ResourceState error={work.error?.message} reload={() => void work.refetch()} />
        )}
        {state && (
          <>
            <label className={s.field}>
              {f.reason}
              <Input.TextArea
                aria-label={f.reason}
                maxLength={500}
                placeholder={f.reasonHint}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            {action.feedback}
            {note && <Alert type="success" role="status" title={f.updated + ' · ' + note} />}
            {canEdit && (
              <section className={s.card}>
                <h2>{f.options}</h2>
                {state.modules.filter((v) => v.current_release_id).length ? (
                  state.modules
                    .filter((v) => v.current_release_id)
                    .map((m) => (
                      <div key={m.id}>
                        <Checkbox
                          checked={picks.includes(m.id)}
                          onChange={(e) =>
                            setPicks((v) => (e.target.checked ? [...v, m.id] : v.filter((k) => k !== m.id)))
                          }
                        >
                          {m.name} · {m.version}
                        </Checkbox>
                        {picks.includes(m.id) && m.sensitive.length > 0 && (
                          <fieldset>
                            <legend>{f.sensitive}</legend>
                            {m.sensitive.map((i) => (
                              <Checkbox
                                key={i.entity_id}
                                checked={sensitive.includes(i.entity_id)}
                                onChange={(e) =>
                                  setSensitive((v) =>
                                    e.target.checked
                                      ? [...v, i.entity_id]
                                      : v.filter((k) => k !== i.entity_id),
                                  )
                                }
                              >
                                {i.title}
                              </Checkbox>
                            ))}
                          </fieldset>
                        )}
                      </div>
                    ))
                ) : (
                  <p>{f.noRelease}</p>
                )}
                <div className={s.actions}>
                  <Button
                    type="primary"
                    disabled={!ready || !picks.length}
                    onClick={() =>
                      void action.run(
                        'recipe.start',
                        {
                          recipe: 'F',
                          reason: reason.trim(),
                          parts: state.modules
                            .filter((m) => picks.includes(m.id) && m.current_release_id)
                            .map((m) => ({
                              module_id: m.id,
                              release_id: m.current_release_id,
                              level: 1,
                              sensitive: m.sensitive
                                .filter((v) => sensitive.includes(v.entity_id))
                                .map((v) => v.entity_id),
                            })),
                        },
                        refresh,
                      )
                    }
                  >
                    {f.register}
                  </Button>
                  <Link to="/ontology/institution">{f.openInstitute}</Link>
                </div>
              </section>
            )}
            <section className={s.card}>
              <h2>{f.batches}</h2>
              {!state.batches.length ? (
                <Empty description={f.emptyBatch} />
              ) : (
                state.batches.map((b) => (
                  <p key={b.batch_id}>
                    <Link to={'?batch=' + encodeURIComponent(b.batch_id)}>{b.batch_id}</Link> ·{' '}
                    {names(b.stage)} ·{' '}
                    {state.institutions.find((i) => i.id === b.tenant_id)?.name || b.tenant_id}
                  </p>
                ))
              )}
            </section>
            {bid && (!file || details.error) && (
              <ResourceState error={details.error?.message} reload={() => void details.refetch()} />
            )}
            {file && (
              <section className={s.card}>
                <h2>
                  {f.stage} · {names(file.stage)}
                </h2>
                {file.modules.map((m) => (
                  <p key={m.id}>
                    {m.name} · {m.release_version} · {f.items} {m.elements} · {f.excluded} {m.excluded}
                  </p>
                ))}
                <Timeline
                  items={file.timeline.map((t) => ({
                    content: names(t.stage) + ' · ' + t.reason + ' · ' + t.at,
                  }))}
                />
                <Decisions file={file} own={!!own && canEdit} busy={!ready} act={act} />
                {!file.alignments.length && !file.conflicts.length && <p>{f.noDiff}</p>}
                {own &&
                  canEdit &&
                  file.stage === 'checking' &&
                  button(f.submit, () => act('fedmodule.submit', {}))}
                {state.steward && ['reviewing', 'withdraw_review'].includes(file.stage) && (
                  <div className={s.actions}>
                    {button(file.stage === 'withdraw_review' ? f.confirmWithdrawal : f.publish, () =>
                      act('onboarding.review', { decision: 'publish' }),
                    )}
                    {button(f.return, () => act('onboarding.review', { decision: 'return' }))}
                  </div>
                )}
              </section>
            )}
            {canEdit && state.published_parts.length > 0 && (
              <section className={s.card}>
                <h2>{f.changes}</h2>
                <div className={s.toolbar}>
                  <Select
                    aria-label={f.selectPart}
                    placeholder={f.selectPart}
                    value={part || undefined}
                    options={state.published_parts.map((v) => ({ value: v.id, label: v.name }))}
                    onChange={setPart}
                  />
                  <Select
                    aria-label={f.level}
                    value={level}
                    options={levels.map((label, value) => ({ label, value }))}
                    onChange={setLevel}
                  />
                  {button(
                    f.share,
                    () => void action.run('sharing.set_level', { module_id: part, level, reason }, refresh),
                    !part,
                  )}
                  {button(
                    f.withdraw,
                    () => void action.run('fedmodule.request_withdraw', { module_id: part, reason }, refresh),
                    !part,
                  )}
                </div>
              </section>
            )}
            {state.steward && <Standards state={state} reason={reason} refresh={() => void work.refetch()} />}
          </>
        )}
      </div>
    </PageLayout>
  );
}
