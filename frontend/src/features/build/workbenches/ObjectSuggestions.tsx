import { Button, Checkbox, Input } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useSessionStore } from '../../../state/session';
import { useRead } from '../../ontology/objects/model';
import { ResourceState } from '../../admin/shared';
import { c, useWorkAction } from './shared';
import s from '../Build.module.css';
type Node = { id: string; title: string };
type Proposal = {
  id: string;
  version: number;
  status: string;
  dataset_version: number;
  properties: { key: string; name: string; identity_candidate: boolean }[];
  relations: Node[];
  rules: Node[];
  impact: {
    direct: Node[];
    indirect: Node[];
    dependent_modules: { id: string; name: string }[];
    truncated: boolean;
  };
};
export default function ObjectSuggestions({ id }: { id: string }) {
  const can = useSessionStore((v) => v.permission_keys.includes('build.edit'));
  return can ? <Editor id={id} /> : null;
}
function Editor({ id }: { id: string }) {
  const [dataset, setDataset] = useState(''),
    [source, setSource] = useState(''),
    [chosen, setChosen] = useState<string[]>([]),
    [keys, setKeys] = useState<string[]>([]),
    [done, setDone] = useState(false);
  const params = { entity_id: id, ...(source && { dataset_id: source }) },
    op = useWorkAction();
  const q = useRead<Proposal>('object.suggest', params),
    p = q.data;
  function pick(v: string, on: boolean) {
    setChosen((x) => (on ? [...x, v] : x.filter((k) => k !== v)));
    if (!on) setKeys((x) => x.filter((k) => k !== v));
  }
  return (
    <section className={s.card}>
      <h2>{c.r8_object_suggest}</h2>
      {op.feedback}
      <div className={s.actions}>
        <Input
          aria-label={c.r8_ledger_id}
          placeholder={c.r8_ledger_id}
          value={dataset}
          onChange={(e) => setDataset(e.target.value)}
        />
        <Button
          disabled={!dataset.trim()}
          onClick={() => {
            setSource(dataset.trim());
            setChosen([]);
            setKeys([]);
            setDone(false);
          }}
        >
          {c.r8_compare_ledger}
        </Button>
      </div>
      {!p || q.error ? (
        <ResourceState error={q.error?.message} reload={() => void q.refetch()} />
      ) : (
        <>
          <details>
            <summary>
              {c.r8_impact} · {p.impact.direct.length + p.impact.indirect.length}
            </summary>
            <ul>
              {[...p.impact.direct, ...p.impact.indirect, ...p.relations, ...p.rules].map((n, i) => (
                <li key={n.id + i}>
                  <Link to={'/ontology/elements/' + encodeURIComponent(n.id)}>{n.title}</Link>
                </li>
              ))}
              {p.impact.dependent_modules.map((m) => (
                <li key={m.id}>{m.name}</li>
              ))}
            </ul>
            {p.impact.truncated && <p>{c.r8_limited}</p>}
          </details>
          {source &&
            (p.properties.length ? (
              <ul>
                {p.properties.map((v) => (
                  <li key={v.key}>
                    <Checkbox
                      checked={chosen.includes(v.key)}
                      onChange={(e) => pick(v.key, e.target.checked)}
                    >
                      {v.name}
                    </Checkbox>
                    {v.identity_candidate && (
                      <Checkbox
                        disabled={!chosen.includes(v.key)}
                        checked={keys.includes(v.key)}
                        onChange={(e) =>
                          setKeys((x) => (e.target.checked ? [...x, v.key] : x.filter((k) => k !== v.key)))
                        }
                      >
                        {c.r8_identity_field}
                      </Checkbox>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p>{c.r8_no_new_fields}</p>
            ))}
          {['draft', 'returned'].includes(p.status) ? (
            <Button
              disabled={!chosen.length || op.busy}
              onClick={() =>
                void op.run(
                  'object.adopt_properties',
                  {
                    ...params,
                    version: p.version,
                    dataset_version: p.dataset_version,
                    keys: chosen,
                    identity: keys,
                  },
                  async () => {
                    setChosen([]);
                    setKeys([]);
                    setDone(true);
                    await q.refetch();
                  },
                )
              }
            >
              {c.r8_adopt_fields}
            </Button>
          ) : (
            <Link to={'/ontology/elements/' + encodeURIComponent(id)}>{c.r8_start_revision}</Link>
          )}
          {done && <p role="status">{c.r6_saved}</p>}
        </>
      )}
    </section>
  );
}
