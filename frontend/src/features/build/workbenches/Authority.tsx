import { Button, Input, Select } from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../../ui';
import { useRead } from '../../ontology/objects/model';
import { ResourceState } from '../../admin/shared';
import { useBuildIdentity } from '../shared';
import { c, useWorkAction } from './shared';
import s from '../Build.module.css';
type Draft = {
  title: string;
  summary: string;
  spec: {
    nodes: { id: string; title?: string; name?: string; label?: string }[];
    sections: { title: string }[];
  };
  warnings: unknown[];
  model: string;
};
export default function Authority() {
  const { key } = useBuildIdentity();
  return <Desk key={key} />;
}
function Desk() {
  const op = useWorkAction(),
    nav = useNavigate();
  const [type, setType] = useState('workflow'),
    [text, setText] = useState(''),
    [material, setMaterial] = useState(''),
    [draft, setDraft] = useState<Draft>();
  const directory = useRead<{ items: { id: string; title: string; status: string }[] }>('authority.list', {});
  return (
    <PageLayout
      variant="workbench"
      header={<PageHeader title={c.r8_authority} extra={<Link to="/authority">{c.r8_canvas}</Link>} />}
    >
      {op.feedback}
      <section className={s.card}>
        <h2>{c.r8_structure}</h2>
        <div className={s.stack}>
          <label>
            {c.r8_document_type}
            <Select
              aria-label={c.r8_document_type}
              value={type}
              onChange={(v) => {
                setType(v);
                setDraft(undefined);
              }}
              options={[
                { value: 'workflow', label: c.r8_process },
                { value: 'organization', label: c.r8_org },
                { value: 'position', label: c.r8_position },
              ]}
            />
          </label>
          <label>
            {c.r8_authority_text}
            <Input.TextArea
              rows={4}
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setDraft(undefined);
              }}
            />
          </label>
          <label>
            {c.r8_material_ref}
            <Input
              value={material}
              onChange={(e) => {
                setMaterial(e.target.value);
                setDraft(undefined);
              }}
            />
          </label>
          <Button
            type="primary"
            disabled={op.busy || (!text.trim() && !material.trim())}
            onClick={() =>
              void op.run<Draft>(
                'authority.suggest',
                {
                  type: type === 'organization' ? 'workflow' : type,
                  subtype: type === 'organization' ? c.r8_org : '',
                  text,
                  material_ids: material ? [material] : [],
                },
                setDraft,
              )
            }
          >
            {c.r8_generate_structure}
          </Button>
        </div>
      </section>
      {draft && (
        <section className={s.card}>
          <h2>{draft.title}</h2>
          <p>{draft.summary}</p>
          <ol>
            {[
              ...draft.spec.nodes.map((v) => v.title || v.label || v.name || c.r8_wait),
              ...draft.spec.sections.map((v) => v.title),
            ].map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ol>
          <p>{draft.model}</p>
          <Button
            disabled={op.busy}
            onClick={() =>
              void op.run<{ id: string }>(
                'authority.draft',
                { draft: { spec: draft.spec, title: draft.title, summary: draft.summary } },
                (r) => nav('/authority/' + encodeURIComponent(r.id)),
              )
            }
          >
            {c.r8_confirm_structure}
          </Button>
        </section>
      )}
      <section className={s.card}>
        <h2>{c.r8_authority_records}</h2>
        {directory.error || !directory.data ? (
          <ResourceState error={directory.error?.message} reload={() => void directory.refetch()} />
        ) : directory.data.items.length ? (
          <ul>
            {directory.data.items.map((v) => (
              <li key={v.id}>
                <Link to={'/authority/' + encodeURIComponent(v.id)}>{v.title}</Link>
              </li>
            ))}
          </ul>
        ) : (
          <p>{c.r8_no_authority}</p>
        )}
      </section>
    </PageLayout>
  );
}
