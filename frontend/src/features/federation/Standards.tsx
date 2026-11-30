import { useState } from 'react';
import { Button, Input, Select, Popconfirm } from 'antd';
import { Link } from 'react-router-dom';
import { useWorkAction } from '../build/workbenches/shared';
import { f, levels, type Work } from './model';
import s from '../build/Build.module.css';

export function Standards({ state, reason, refresh }: { state: Work; reason: string; refresh: () => void }) {
  const action = useWorkAction();
  const [a, setA] = useState(''),
    [b, setB] = useState(''),
    [level, setLevel] = useState(1),
    [domain, setDomain] = useState(''),
    [name, setName] = useState(''),
    [key, setKey] = useState(''),
    [release, setRelease] = useState(state.core_release?.id || ''),
    [record, setRecord] = useState(''),
    [cs, setCs] = useState(''),
    [part, setPart] = useState('');
  const disabled = action.busy || !reason.trim();
  const run = (cap: string, body: object) =>
    void action.run<{ id?: string; changeset_id?: string; stage?: string; entity_id?: string }>(
      cap,
      body,
      (data) => {
        setRecord(data.entity_id || data.id || data.stage || f.saved);
        if (data.changeset_id) setCs(data.changeset_id);
        if (cap === 'groupcore.manage' && 'action' in body && body.action === 'submit_release' && data.id)
          setRelease(data.id);
        refresh();
      },
    );
  const orgs = state.institutions.map((v) => ({ value: v.id, label: v.name }));
  const confirm = (title: string, fn: () => void, block = false) => (
    <Popconfirm title={title + '？'} onConfirm={fn} okText={title}>
      <Button disabled={disabled || block}>{title}</Button>
    </Popconfirm>
  );
  return (
    <section className={s.stack}>
      <h2>{f.governance}</h2>
      {action.feedback}
      {record && (
        <p role="status">
          {f.updated} · {record}
        </p>
      )}
      <section className={s.card}>
        <h3>{f.core}</h3>
        <div className={s.actions}>
          <Button disabled={disabled} onClick={() => run('groupcore.manage', { action: 'prepare', reason })}>
            {f.prepare}
          </Button>
          {cs && <Link to={'/build/changesets/' + cs}>{f.proposal}</Link>}
        </div>
        {state.core.length > 0 && (
          <>
            <div className={s.toolbar}>
              <Select
                aria-label={f.template}
                placeholder={f.template}
                value={key || undefined}
                options={state.core.map((v) => ({ value: v.key, label: v.name }))}
                onChange={setKey}
              />
              {confirm(f.coreDraft, () => run('groupcore.manage', { action: 'draft', key, reason }), !key)}
              {state.core.find((v) => v.key === key)?.entity_id && (
                <Link to={'/ontology/elements/' + state.core.find((v) => v.key === key)?.entity_id}>
                  {f.inspect}
                </Link>
              )}
            </div>
            <div className={s.toolbar}>
              {confirm(f.versionReview, () => run('groupcore.manage', { action: 'submit_release', reason }))}
              <label>
                {f.release}
                <Input value={release} onChange={(e) => setRelease(e.target.value)} />
              </label>
              {confirm(
                f.approveRelease,
                () => run('groupcore.manage', { action: 'publish', release_id: release, reason }),
                !release,
              )}
            </div>
          </>
        )}
      </section>
      <section className={s.card}>
        <h3>{f.wall}</h3>
        <div className={s.toolbar}>
          <Select
            aria-label={f.origin}
            placeholder={f.origin}
            value={a || undefined}
            options={orgs}
            onChange={setA}
          />
          <Select
            aria-label={f.target}
            placeholder={f.target}
            value={b || undefined}
            options={orgs}
            onChange={setB}
          />
          <Select
            aria-label={f.level}
            value={level}
            options={levels.map((label, value) => ({ label, value }))}
            onChange={setLevel}
          />
          {confirm(
            f.saveWall,
            () => run('barrier.manage', { a_tenant: a, b_tenant: b, max_level: level, reason }),
            !a || !b || a === b,
          )}
        </div>
      </section>
      <section className={s.card}>
        <h3>{f.purpose}</h3>
        <div className={s.toolbar}>
          <Input
            aria-label={f.module}
            placeholder={f.module}
            value={part}
            onChange={(e) => setPart(e.target.value)}
          />
          {confirm(f.purpose, () => run('sharing.register_purpose', { fed_module_id: part, reason }), !part)}
        </div>
      </section>
      <section className={s.card}>
        <h3>{f.domains}</h3>
        <p>
          {state.domains
            .filter((d) => d.status === 'active')
            .map((d) => d.name)
            .join(' · ')}
        </p>
        <div className={s.toolbar}>
          <Input
            aria-label={f.domainCode}
            placeholder={f.domainCode}
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
          />
          <Input
            aria-label={f.domain}
            placeholder={f.domain}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          {confirm(f.saveDomain, () => run('domainmap.manage', { code: domain, name }), !name || !domain)}
        </div>
      </section>
    </section>
  );
}
