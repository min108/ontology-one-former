import { Button, Space } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useSessionStore } from '../../../state/session';
import { c, choices, Field, Operation, Pick, statusText, type Props } from './shared';
import styles from '../Build.module.css';
export function Refinement({ data, canEdit, reload }: Props) {
  const [open, setOpen] = useState(false),
    [materials, setMaterials] = useState<string[]>([]),
    [matters, setMatters] = useState<string[]>([]);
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
export function Delivery({ data, canReview, reload }: Props) {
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
          {data.audit.missing.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ul>
      )}
      {canReview && (
        <Button onClick={() => setOpen(true)} disabled={!data.audit.ready}>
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
      {open && (
        <Operation
          title={c.archive}
          confirmText={c.archive}
          capability="special.deliver"
          input={{ project_id: data.project.id, version: data.project.version, archive: true, note }}
          valid={note.trim().length >= 6}
          after={reload}
          onClose={() => setOpen(false)}
        >
          <p>{c.archiveHint}</p>
          <Field name={c.deliveryNote} value={note} onChange={setNote} multiline />
        </Operation>
      )}
    </section>
  );
}
