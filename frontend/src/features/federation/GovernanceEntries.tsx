import { useState } from 'react';
import { Button, Input, Select, Popconfirm } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { api } from '../../api/client';
import { useSessionStore } from '../../state/session';
import { useBuildIdentity } from '../build/shared';
import { useWorkAction } from '../build/workbenches/shared';
import { invoke } from '../ontology/objects/model';
import type { User } from '../identity/contracts';
import { f, type Work } from './model';
import s from '../build/Build.module.css';

export function DutyEditor({ users }: { users: User[] }) {
  const session = useSessionStore((x) => x.session),
    action = useWorkAction();
  const [user, setUser] = useState(''),
    [reason, setReason] = useState(''),
    [note, setNote] = useState('');
  if (!session?.user.is_superadmin || session.workspace.tenant_id !== 'hq') return null;
  function change(enabled: boolean) {
    void action.run('user.group_duty', { user_id: user, enabled, reason }, () =>
      setNote(enabled ? f.grant : f.revoke),
    );
  }
  return (
    <details className={s.card}>
      <summary>{f.duty}</summary>
      <div className={s.toolbar}>
        <Select
          aria-label={f.duty}
          placeholder={terms.labels.identity_name}
          value={user || undefined}
          onChange={setUser}
          options={users
            .filter((v) => v.home_tenant_id === 'hq' && v.id !== session.user.id && v.is_active)
            .map((v) => ({ value: v.id, label: v.display_name + ' · ' + v.username }))}
        />
        <Input
          aria-label={f.reason}
          placeholder={f.reason}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        {[true, false].map((enabled) => (
          <Popconfirm
            key={String(enabled)}
            title={enabled ? f.grant : f.revoke}
            onConfirm={() => change(enabled)}
          >
            <Button disabled={!user || !reason.trim() || action.busy}>{enabled ? f.grant : f.revoke}</Button>
          </Popconfirm>
        ))}
      </div>
      {action.feedback}
      {note && (
        <p role="status">
          {f.updated} · {note}
        </p>
      )}
    </details>
  );
}
export function FederationInbox() {
  const { key } = useBuildIdentity(),
    keys = useSessionStore((s) => s.permission_keys);
  const work = useQuery({
    queryKey: ['federation-review', key],
    queryFn: ({ signal }) => invoke<Work>('fedmodule.workspace', {}, signal),
    enabled: keys.includes('federation.steward'),
    retry: false,
  });
  const session = useSessionStore((s) => s.session);
  const eligible =
    session?.workspace.tenant_id === 'hq' &&
    !!session &&
    !session.workspace.readonly &&
    ['admin', 'reviewer'].includes(session.user.role);
  const links = useQuery({
    queryKey: ['group-link-inbox', key],
    queryFn: ({ signal }) =>
      api<{ items: { id: string; label: string; status: string }[] }>('/federation/links', { signal }),
    enabled: eligible,
    retry: false,
  });
  const pending = work.data?.batches.filter((v) => ['reviewing', 'withdraw_review'].includes(v.stage)) || [],
    historical = links.data?.items?.filter((v) => v.status === 'pending') || [];
  if (!pending.length && !historical.length) return null;
  return (
    <section className={s.card}>
      <h2>{f.review}</h2>
      {pending.map((v) => (
        <p key={v.batch_id}>
          <Link to={'/govern/federation?batch=' + encodeURIComponent(v.batch_id)}>{v.batch_id}</Link> ·{' '}
          {work.data?.institutions.find((i) => i.id === v.tenant_id)?.name}
        </p>
      ))}
      {historical.map((v) => (
        <p key={v.id}>
          <Link to="/group/links">
            {f.legacyReview} · {v.label}
          </Link>
        </p>
      ))}
    </section>
  );
}
