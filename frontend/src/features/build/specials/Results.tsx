import { Button, Checkbox, Space } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useSessionStore } from '../../../state/session';
import { c, choices, Field, Operation, Pick, statusText, type Props, type SpecialData } from './shared';
import styles from '../Build.module.css';

function checkHref(check: SpecialData['audit']['checks'][number]) {
  if (check.task_id) return '/tasks/' + encodeURIComponent(check.task_id);
  const params = new URLSearchParams({ panel: check.panel });
  if (check.material_title) params.set('mq', check.material_title);
  if (check.matter_id) params.set('matter', check.matter_id);
  if (check.evidence_id) params.set('evidence', check.evidence_id);
  return '?' + params;
}
export function Refinement({ data, canEdit, reload }: Props) {
  const [params] = useSearchParams();
  const [open, setOpen] = useState(false),
    [materials, setMaterials] = useState<string[]>(() =>
      params
        .getAll('material')
        .filter((id) => data.materials.some((m) => m.kind === 'material' && m.id === id)),
    ),
    [matters, setMatters] = useState<string[]>(() =>
      params.getAll('matter').filter((id) => data.matters.some((m) => m.id === id)),
    );
  const working = data.jobs.some((j) => ['queued', 'running'].includes(j.status));
  return (
    <section className={styles.card}>
      <h2>{c.refineStep}</h2>
      <p>{c.hintRefine}</p>
      {canEdit && (
        <Button
          disabled={working || !data.matters.length || !data.materials.some((v) => v.kind === 'material')}
          onClick={() => setOpen(true)}
        >
          {c.prepare}
        </Button>
      )}
      <Link to="?panel=review">{c.reviewStep}</Link>
      {data.jobs.map((j) => (
        <article key={j.id}>
          <p>
            {j.message} · {statusText(j.status)}
          </p>
          {j.result?.coverage && (
            <ul>
              {Object.entries(j.result.coverage).map(([id, r]) => (
                <li key={id}>
                  {r.title} · {r.processed} / {r.parts}
                </li>
              ))}
            </ul>
          )}
          {!!j.result?.invalid_candidates?.length && (
            <details>
              <summary>{c.invalidCandidates}</summary>
              <ul>
                {j.result.invalid_candidates.map((item, i) => (
                  <li key={i}>
                    {item.title} · {item.reason}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {j.result?.changeset_id && (
            <Link to={'/build/changesets/' + encodeURIComponent(j.result.changeset_id)}>{c.proposal}</Link>
          )}
        </article>
      ))}
      {open && (
        <Operation
          title={c.prepare}
          capability="special.refine"
          input={{ project_id: data.project.id, material_ids: materials, matter_ids: matters }}
          valid={materials.length > 0 && materials.length <= 40 && matters.length > 0}
          after={reload}
          onClose={() => setOpen(false)}
        >
          <Pick
            name={c.chooseMatters}
            multiple
            values={matters}
            onChange={setMatters}
            options={choices(data.matters)}
          />
          {matters.length > 0 && (
            <Button
              onClick={() =>
                setMaterials(
                  data.materials
                    .filter(
                      (m) =>
                        m.kind === 'material' &&
                        m.registration.disposition === 'usable' &&
                        m.matter_ids.some((id) => matters.includes(id)),
                    )
                    .map((m) => m.id),
                )
              }
            >
              {c.selectRelated}
            </Button>
          )}
          <Pick
            name={c.selectInputs}
            multiple
            values={materials}
            onChange={setMaterials}
            options={choices(data.materials.filter((v) => v.kind === 'material'))}
          />
        </Operation>
      )}
    </section>
  );
}
export function Delivery({ data, canReview, reload, canReopen }: Props & { canReopen: boolean }) {
  const [archive, setArchive] = useState(true),
    [reopen, setReopen] = useState(false);
  const [open, setOpen] = useState(false),
    [note, setNote] = useState('');
  const tenant = useSessionStore((s) => s.session?.workspace.tenant_id ?? '');
  return (
    <section className={styles.card}>
      <h2>{c.deliveryStep}</h2>
      <h3>{c.assessment}</h3>
      {data.audit.ready ? (
        <p>{c.ready}</p>
      ) : (
        <ul>
          {data.audit.checks.map((check, i) => (
            <li key={i}>
              {check.message} <Link to={checkHref(check)}>{c.resolveCheck}</Link>
            </li>
          ))}
        </ul>
      )}
      {canReview && (
        <Button
          onClick={() => {
            setOpen(true);
            setArchive(true);
            setNote('');
          }}
          disabled={!data.audit.ready}
        >
          {c.archive}
        </Button>
      )}
      <h3>{c.versions}</h3>
      {!data.deliveries.length && <p>{c.noRecords}</p>}
      {data.deliveries.map((d) => (
        <article key={d.id}>
          <h4>
            V{d.version} · {d.note}
          </h4>
          <p>{d.created_at}</p>
          <Space wrap>
            {[
              ['html', c.html],
              ['json', c.json],
              ['docx', c.complete],
            ].map(([format, label]) => (
              <a
                key={format}
                href={
                  '/api/special-projects/' +
                  encodeURIComponent(data.project.id) +
                  '/deliveries/' +
                  encodeURIComponent(d.id) +
                  '/export?' +
                  new URLSearchParams({ format, workspace_id: tenant })
                }
                download
              >
                {label}
              </a>
            ))}
          </Space>
        </article>
      ))}
      {(data.outputs.length > 0 || data.collections?.length > 0) && (
        <>
          <h3>{c.relatedOutputs}</h3>
          <ul>
            {data.collections?.map((row) => (
              <li key={row.id}>
                <Link to={'/knowledge/collections/' + encodeURIComponent(row.id)}>{row.title}</Link>
              </li>
            ))}
            {data.outputs.map((row) => (
              <li key={row.id}>
                <Link to={'/assets/' + encodeURIComponent(row.id)}>{row.title}</Link> ·{' '}
                {statusText(row.status)}
              </li>
            ))}
          </ul>
        </>
      )}
      {canReopen && (
        <Button
          onClick={() => {
            setReopen(true);
            setNote('');
          }}
        >
          {c.reopenProject}
        </Button>
      )}
      {reopen && (
        <Operation
          title={c.reopenProject}
          capability="special.reopen"
          input={{ project_id: data.project.id, version: data.project.version, reason: note }}
          valid={Boolean(note.trim())}
          after={reload}
          onClose={() => setReopen(false)}
        >
          <Field name={c.reason} value={note} onChange={setNote} multiline />
        </Operation>
      )}
      {open && (
        <Operation
          title={c.deliverVersion}
          confirmText={archive ? c.archive : c.deliverVersion}
          capability="special.deliver"
          input={{ project_id: data.project.id, version: data.project.version, archive, note }}
          valid={note.trim().length >= 6}
          after={reload}
          onClose={() => setOpen(false)}
        >
          <Checkbox checked={archive} onChange={(e) => setArchive(e.target.checked)}>
            {c.archiveOption}
          </Checkbox>
          <p>{archive ? c.archiveHint : c.keepOpen}</p>
          <Field name={c.deliveryNote} value={note} onChange={setNote} multiline />
        </Operation>
      )}
    </section>
  );
}
