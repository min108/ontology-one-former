import { Button, Checkbox } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { selectableEntities } from '../../ontology/selectableEntities';
import { useRead } from '../../ontology/objects/model';
import { ResourceState, useResource } from '../../admin/shared';
import {
  c,
  choices,
  Field,
  labels,
  Operation,
  PageNav,
  Pick,
  type Period,
  type Material,
  type Props,
  type Row,
} from './shared';
import styles from '../Build.module.css';
export function Scope({ data, canEdit, reload }: Props) {
  const { project } = data,
    p = project.payload;
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState(p.scope),
    [owner, setOwner] = useState(p.owner ?? ''),
    [period, setPeriod] = useState(p.work_period ?? ''),
    [conclusion, setConclusion] = useState(p.original_work_conclusion ?? ''),
    [original, setOriginal] = useState(p.original_work_status ?? ''),
    [objective, setObjective] = useState(p.objective ?? ''),
    [orgs, setOrgs] = useState<string[]>(p.subject_org_ids ?? []),
    [search, setSearch] = useState(''),
    [periods, setPeriods] = useState<Period[]>(p.role_periods ?? []);
  const directory = useResource<{ items: Row[] }>(
    '/entities?kind=organization&page_size=200&q=' + encodeURIComponent(search),
  );
  const known = choices(directory.data?.items ?? []);
  const orgChoices = [
    ...known,
    ...Array.from(new Set([...orgs, ...(p.subject_org_ids ?? []), ...periods.map((row) => row.org_id ?? '')]))
      .filter((id) => id && !known.some((row) => row.value === id))
      .map((id) => ({ value: id, label: id })),
  ];
  const orgName = (id: string) => orgChoices.find((row) => row.value === id)?.label ?? id;
  const reset = () => {
    setScope(p.scope);
    setObjective(p.objective ?? '');
    setOrgs(p.subject_org_ids ?? []);
    setSearch('');
    setOwner(p.owner ?? '');
    setPeriod(p.work_period ?? '');
    setConclusion(p.original_work_conclusion ?? '');
    setOriginal(p.original_work_status ?? '');
    setPeriods(p.role_periods ?? []);
    setOpen(true);
  };
  return (
    <section className={styles.card}>
      <h2>{c.scopeStep}</h2>
      <dl>
        {[
          [c.workType, p.work_type],
          [c.scope, p.scope],
          [c.objective, p.objective],
          [c.subjectOrgs, p.subject_org_ids?.map(orgName).join('、')],
          [c.owner, p.owner],
          [c.period, p.work_period],
          [c.originalStatus, p.original_work_status],
          [c.conclusion, p.original_work_conclusion],
        ].map(
          ([name, value]) =>
            value && (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ),
        )}
      </dl>
      {p.role_periods?.map((row, i) => (
        <p key={i}>
          {row.subject_label} · {row.role} · {row.start}–{row.end} {row.org_id && orgName(row.org_id)}
        </p>
      ))}
      {canEdit && <Button onClick={reset}>{c.scopeEdit}</Button>}
      {open && (
        <Operation
          title={c.scopeEdit}
          capability="special.save"
          input={{
            project_id: project.id,
            version: project.version,
            scope,
            objective,
            subject_org_ids: orgs,
            owner,
            work_period: period,
            original_work_status: original,
            original_work_conclusion: conclusion,
            role_periods: periods,
          }}
          valid={
            Boolean(scope.trim()) &&
            periods.every(
              (x) => x.subject_label.trim() && x.role.trim() && x.start && x.end && x.end >= x.start,
            )
          }
          after={reload}
          onClose={() => setOpen(false)}
        >
          <Field name={c.scope} value={scope} onChange={setScope} multiline />
          <Field name={c.objective} value={objective} onChange={setObjective} />
          <Pick
            name={c.subjectOrgs}
            multiple
            values={orgs}
            options={orgChoices}
            onChange={setOrgs}
            onSearch={setSearch}
          />
          <Field name={c.owner} value={owner} onChange={setOwner} />
          <Field name={c.period} value={period} onChange={setPeriod} />
          <Field name={c.originalStatus} value={original} onChange={setOriginal} />
          <Field name={c.conclusion} value={conclusion} onChange={setConclusion} multiline />
          {periods.map((row, i) => (
            <fieldset key={i}>
              <legend>{c.rolePeriods}</legend>
              {(['subject_label', 'role', 'start', 'end'] as const).map((key, j) => (
                <label key={key}>
                  {[c.subjectName, c.role, c.from, c.until][j]}
                  <input
                    type={j > 1 ? 'date' : 'text'}
                    value={row[key]}
                    onChange={(e) =>
                      setPeriods(periods.map((v, k) => (k === i ? { ...v, [key]: e.target.value } : v)))
                    }
                  />
                </label>
              ))}
              <Pick
                name={c.roleOrg}
                values={row.org_id ? [row.org_id] : []}
                options={orgChoices}
                onSearch={setSearch}
                onChange={([org_id]) => setPeriods(periods.map((v, k) => (k === i ? { ...v, org_id } : v)))}
              />
              <Button onClick={() => setPeriods(periods.filter((_, k) => k !== i))}>{c.remove}</Button>
            </fieldset>
          ))}
          <Button
            onClick={() => setPeriods([...periods, { subject_label: '', role: '', start: '', end: '' }])}
          >
            {c.addPeriod}
          </Button>
        </Operation>
      )}
    </section>
  );
}

export function MaterialsPanel({ data, canEdit, reload }: Props) {
  const [open, setOpen] = useState(false),
    [kind, setKind] = useState<'material' | 'dataset'>('material'),
    [search, setSearch] = useState(''),
    [picked, setPicked] = useState<string[]>([]),
    [category, setCategory] = useState('other'),
    [disposition, setDisposition] = useState('pending'),
    [reviewed, setReviewed] = useState(false),
    [related, setRelated] = useState<string[]>([]),
    [matters, setMatters] = useState<string[]>([]),
    [note, setNote] = useState(''),
    [offset, setOffset] = useState(0),
    [batch, setBatch] = useState<string[]>([]);
  const [params, setParams] = useSearchParams();
  const chosenCategory = params.get('category') ?? '',
    titleQuery = params.get('mq') ?? '';
  function filter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }
  const listed = useRead<{ items: Row[]; total: number }>(
    'source.list',
    { kind, offset },
    open && !search.trim(),
  );
  const ranked = useResource<{ items: (Row & { payload: unknown })[]; total: number }>(
    '/entities?' +
      new URLSearchParams({
        kind,
        q: search.trim(),
        page_size: '40',
        page: String(1 + Math.floor(offset / 40)),
      }),
    open && Boolean(search.trim()),
  );
  const matches = search.trim() ? selectableEntities(ranked.data?.items) : (listed.data?.items ?? []);
  const options = choices([
    ...matches,
    ...data.materials.filter((row) => picked.includes(row.id) && !matches.some((hit) => hit.id === row.id)),
  ]);
  const rows = data.materials.filter(
    (m) =>
      (!chosenCategory || m.registration.category === chosenCategory) &&
      (m.title + ' ' + m.registration.note).includes(titleQuery.trim()),
  );
  function start(row?: Material) {
    setPicked(row ? [row.id] : []);
    setKind(row?.kind === 'dataset' ? 'dataset' : 'material');
    setCategory(row?.registration.category ?? 'other');
    setDisposition(row?.registration.disposition ?? 'pending');
    setReviewed(row?.registration.reviewed ?? false);
    setRelated(row?.registration.related_material_id ? [row.registration.related_material_id] : []);
    setMatters(row?.matter_ids ?? []);
    setNote(row?.registration.note ?? '');
    setSearch('');
    setOffset(0);
    setOpen(true);
  }
  const needsOriginal = ['duplicate', 'superseded'].includes(disposition);
  return (
    <section className={styles.card}>
      <h2>{c.collectStep}</h2>
      {canEdit && (
        <div>
          <Button onClick={() => start()}>{c.addSources}</Button>{' '}
          <Link to={'/materials?' + new URLSearchParams({ upload: '1', project_id: data.project.id })}>
            {c.uploadMaterial}
          </Link>{' '}
          <Link to={'/datasets?' + new URLSearchParams({ upload: '1', project_id: data.project.id })}>
            {c.uploadDataset}
          </Link>
        </div>
      )}
      {data.materials.length > 0 && (
        <>
          <Field name={c.narrow} value={titleQuery} onChange={(value) => filter('mq', value)} />
          <Pick
            name={c.kind}
            values={chosenCategory ? [chosenCategory] : []}
            options={labels(data.categories)}
            onChange={([v]) => filter('category', v ?? '')}
          />
        </>
      )}
      {rows.length === 0 ? (
        <p>{c.noRecords}</p>
      ) : (
        <ul>
          {rows.map((row) => (
            <li key={row.id}>
              {canEdit && (
                <Checkbox
                  aria-label={row.title}
                  checked={batch.includes(row.id)}
                  onChange={(e) =>
                    setBatch(e.target.checked ? [...batch, row.id] : batch.filter((x) => x !== row.id))
                  }
                />
              )}
              <Link to={(row.kind === 'dataset' ? '/datasets/' : '/materials/') + encodeURIComponent(row.id)}>
                {row.title}
              </Link>{' '}
              · {data.categories[row.registration.category]} ·{' '}
              {data.dispositions[row.registration.disposition]}
              {row.registration.note && <p>{row.registration.note}</p>}
              {row.matter_ids.map((id) => (
                <Link key={id} to={'?' + new URLSearchParams({ panel: 'matters', matter: id })}>
                  {data.matters.find((m) => m.id === id)?.title}
                </Link>
              ))}
              {canEdit && <Button onClick={() => start(row)}>{c.recheck}</Button>}
            </li>
          ))}
        </ul>
      )}
      {canEdit && batch.length > 0 && (
        <div>
          <Button
            onClick={() => {
              start();
              setPicked(batch);
            }}
          >
            {c.recheck} · {batch.length}
          </Button>{' '}
          {batch.some((id) => data.materials.some((m) => m.id === id && m.kind === 'material')) && (
            <Link
              to={
                '?' +
                new URLSearchParams([
                  ['panel', 'refinement'],
                  ...batch
                    .filter((id) => data.materials.some((m) => m.id === id && m.kind === 'material'))
                    .map((id) => ['material', id]),
                ])
              }
            >
              {c.prepare}
            </Link>
          )}
        </div>
      )}
      {open && (
        <Operation
          title={c.addSources}
          capability="special.collect"
          input={{
            project_id: data.project.id,
            material_ids: picked,
            matter_ids: matters,
            registration: {
              category,
              disposition,
              reviewed,
              classification_confirmed: reviewed,
              note,
              ...(needsOriginal ? { related_material_id: related[0] } : {}),
            },
          }}
          valid={Boolean(picked.length && (!needsOriginal || related.length))}
          after={reload}
          onClose={() => setOpen(false)}
        >
          <Pick
            name={c.sourceKind}
            values={[kind]}
            options={[
              { value: 'material', label: c.docs },
              { value: 'dataset', label: c.rows },
            ]}
            onChange={(v) => {
              setKind(v[0] === 'dataset' ? 'dataset' : 'material');
              setOffset(0);
            }}
          />
          <Pick
            name={c.chooseSources}
            values={picked}
            onChange={setPicked}
            options={options}
            multiple
            onSearch={(q) => {
              setSearch(q);
              setOffset(0);
            }}
          />
          {(ranked.error || listed.error) && (
            <ResourceState
              error={ranked.error ?? listed.error?.message}
              reload={() => {
                ranked.reload();
                void listed.refetch();
              }}
            />
          )}
          <PageNav
            offset={offset}
            total={(search.trim() ? ranked.data?.total : listed.data?.total) ?? 0}
            onChange={setOffset}
          />
          <Pick
            name={c.kind}
            values={[category]}
            onChange={(v) => setCategory(v[0] ?? 'other')}
            options={labels(data.categories)}
          />
          <Pick
            name={c.disposition}
            values={[disposition]}
            onChange={(v) => setDisposition(v[0] ?? 'pending')}
            options={labels(data.dispositions)}
          />
          {needsOriginal && (
            <Pick
              name={c.related}
              values={related}
              onChange={setRelated}
              options={choices(data.materials.filter((m) => !picked.includes(m.id)))}
            />
          )}
          <Pick
            name={c.reuseMatter}
            values={matters}
            onChange={setMatters}
            multiple
            options={choices(data.matters)}
          />
          <Field name={c.note} value={note} onChange={setNote} multiline />
          <Checkbox checked={reviewed} onChange={(e) => setReviewed(e.target.checked)}>
            {c.reviewed}
          </Checkbox>
        </Operation>
      )}
    </section>
  );
}
