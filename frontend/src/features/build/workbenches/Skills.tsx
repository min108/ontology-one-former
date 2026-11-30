import { Alert, Button, Input } from 'antd';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { PageHeader, PageLayout, StatusTag } from '../../../ui';
import { useSessionStore } from '../../../state/session';
import { useRead } from '../../ontology/objects/model';
import { ResourceState } from '../../admin/shared';
import { useBuildIdentity } from '../shared';
import { c, useWorkAction } from './shared';
import s from '../Build.module.css';

type Item = {
  id: string;
  title: string;
  summary: string;
  status: string;
  version: number;
  scripts_disabled?: boolean;
};
type Validation = {
  validation: { valid: boolean; errors: { path: string; message: string }[] };
  package_revision: number;
};
type Explanation = { next: string; outcome: string; failures: { case: number; message: string }[] };
export function SkillDesk({ shelf = false }: { shelf?: boolean }) {
  const { id = '' } = useParams(),
    { key } = useBuildIdentity();
  return <Desk key={[key, id, shelf].join('/')} id={id} shelf={shelf} />;
}
function Desk({ shelf, id }: { shelf: boolean; id: string }) {
  const op = useWorkAction(),
    nav = useNavigate(),
    [q, setQ] = useState(''),
    [title, setTitle] = useState(''),
    [summary, setSummary] = useState('');
  const [picked, setPicked] = useState(''),
    [input, setInput] = useState('{}'),
    [reply, setReply] = useState(''),
    [inputError, setInputError] = useState('');
  const canBuild = useSessionStore((x) => x.permission_keys.includes('build.edit'));
  const directory = useRead<{ items: Item[] }>(
    shelf ? 'skill.list' : 'skill.workbench',
    { q, limit: 50 },
    !id,
  );
  const read = useRead<Item>('skill.package_card', { skill_id: id }, Boolean(id) && !shelf);
  const params = { skill_id: id, version: read.data?.version };
  const validation = useRead<Validation>('skill.validate', params, Boolean(read.data));
  const explanation = useRead<Explanation>('skill.explain_failure', params, Boolean(read.data));
  const download = useRead<{ download: string }>('skill.export', params, Boolean(read.data));
  const contract = useRead<{ inputs: unknown; outputs: unknown; scripts_disabled: boolean }>(
    'skill.get',
    { skill_id: picked },
    shelf && Boolean(picked),
  );
  const label = shelf ? c.r8_shelf : c.r8_skills;
  function execute() {
    let value: unknown;
    try {
      value = JSON.parse(input);
      setInputError('');
    } catch {
      setInputError(c.r8_valid_json);
      return;
    }
    void op.run<unknown>('skill.execute', { skill_id: picked, input: value }, (r) =>
      setReply(JSON.stringify(r, null, 2)),
    );
  }
  return (
    <PageLayout
      variant={id ? 'archive' : 'list'}
      header={
        <PageHeader
          title={read.data?.title || label}
          back={id ? { href: '/build/skills', label } : undefined}
          extra={
            !shelf && (
              <Link to={id ? '/skill-development/' + encodeURIComponent(id) : '/skill-development'}>
                {id ? c.r8_edit_package : c.r8_import_package}
              </Link>
            )
          }
        />
      }
    >
      {op.feedback}
      {id ? (
        <>
          {read.error || !read.data ? (
            <ResourceState error={read.error?.message} reload={() => void read.refetch()} />
          ) : (
            <>
              <section className={s.card}>
                <h2>{c.r8_validation}</h2>
                <StatusTag status={read.data.status} />
                {validation.data ? (
                  <>
                    <p>
                      {c.r8_package_version} {validation.data.package_revision} ·{' '}
                      {validation.data.validation.valid ? c.r8_pass : c.r8_wait}
                    </p>
                    <ul>
                      {validation.data.validation.errors.map((v, i) => (
                        <li key={i}>{v.message}</li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <ResourceState error={validation.error?.message} reload={() => void validation.refetch()} />
                )}
                <div className={s.actions}>
                  <Link to={'/skill-development/' + encodeURIComponent(id)}>{c.r8_edit_package}</Link>
                  {download.data && (
                    <a href={download.data.download} download>
                      {c.r8_export_package}
                    </a>
                  )}
                </div>
              </section>
              <section className={s.card}>
                <h2>{c.r8_test}</h2>
                {read.data.scripts_disabled && <Alert type="info" title={c.r12_scripts_disabled} />}
                <p>{explanation.data?.next}</p>
                <ul>
                  {explanation.data?.failures.map((v) => (
                    <li key={v.case}>
                      {v.case} · {v.message}
                    </li>
                  ))}
                </ul>
                <Button
                  disabled={
                    !canBuild ||
                    Boolean(read.data.scripts_disabled) ||
                    !validation.data?.validation.valid ||
                    !['draft', 'returned'].includes(read.data.status)
                  }
                  loading={op.busy}
                  onClick={() =>
                    void op.run('skill.test', params, async () => {
                      await explanation.refetch();
                      await read.refetch();
                    })
                  }
                >
                  {c.r8_run_test}
                </Button>
              </section>
            </>
          )}
        </>
      ) : (
        <>
          {!shelf && canBuild && (
            <section className={s.card}>
              <h2>{c.r8_skill_draft}</h2>
              <div className={s.stack}>
                <label>
                  {c.r8_title}
                  <Input value={title} onChange={(e) => setTitle(e.target.value)} />
                </label>
                <label>
                  {c.r8_purpose}
                  <Input value={summary} onChange={(e) => setSummary(e.target.value)} />
                </label>
                <Button
                  type="primary"
                  disabled={op.busy || !title.trim()}
                  onClick={() =>
                    void op.run<Item>('recipe.start', { recipe: 'D', title, summary }, (x) =>
                      nav('/build/skills/' + encodeURIComponent(x.id)),
                    )
                  }
                >
                  {c.r8_create_skill}
                </Button>
              </div>
            </section>
          )}
          <section className={s.card}>
            <h2>{shelf ? c.r8_available : c.r8_packages}</h2>
            <Input.Search aria-label={c.r8_search} placeholder={c.r8_search} onSearch={setQ} />
            {directory.error || !directory.data ? (
              <ResourceState error={directory.error?.message} reload={() => void directory.refetch()} />
            ) : directory.data.items.length ? (
              <ul>
                {directory.data.items.map((x) => (
                  <li key={x.id}>
                    {shelf ? (
                      <Button
                        type="link"
                        onClick={() => {
                          setPicked(x.id);
                          setReply('');
                        }}
                      >
                        {x.title}
                      </Button>
                    ) : (
                      <Link to={'/build/skills/' + encodeURIComponent(x.id)}>{x.title}</Link>
                    )}{' '}
                    {x.summary}
                  </li>
                ))}
              </ul>
            ) : (
              <p>{c.r8_no_skills}</p>
            )}
          </section>
          {picked && (
            <section className={s.card}>
              <h2>{c.r8_execute}</h2>
              {contract.data?.scripts_disabled && <Alert type="info" title={c.r12_scripts_disabled} />}
              {contract.data && (
                <details>
                  <summary>{c.r8_contract}</summary>
                  <pre>{JSON.stringify(contract.data.inputs, null, 2)}</pre>
                </details>
              )}
              <label>
                {c.r8_inputs}
                <Input.TextArea rows={3} value={input} onChange={(e) => setInput(e.target.value)} />
              </label>
              {inputError && <Alert type="error" title={inputError} />}
              <Button
                disabled={!contract.data || contract.data.scripts_disabled || op.busy}
                onClick={execute}
              >
                {c.r8_execute}
              </Button>
              {reply && <pre>{reply}</pre>}
            </section>
          )}
        </>
      )}
    </PageLayout>
  );
}
