import { Button } from 'antd';
import { ListTodo, RefreshCw } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useSessionStore } from '../../state/session';
import { terms } from '../../i18n/zh-CN';
import { read, labels } from './model';
import s from './Activity.module.css';
const c = terms.labels;
export type HarnessActivityItem = {
  id: string;
  run_id?: string;
  kind: string;
  title: string;
  status: string;
  entity_id?: string;
  session_id?: string;
  href?: string;
  updated_at?: string;
  created_at?: string;
  message?: string;
};
const pageKinds = new Set([
  'ai_ask',
  'authority_assist',
  'project_plan',
  'placement_suggest',
  'dataset_mapping',
  'material_reading',
  'material_segments',
  'experience_start',
  'experience_turn',
  'experience_question',
  'experience_proposal',
]);
export function activityHref(item: HarnessActivityItem) {
  const href = item.href || '';
  if (!href) {
    const run = item.run_id || item.id;
    if (item.kind === 'application' && item.session_id)
      return '/applications?' + new URLSearchParams({ session: item.session_id, run }).toString();
    if (item.kind === 'skill_author' && item.entity_id)
      return (
        '/skill-development/' +
        encodeURIComponent(item.entity_id) +
        '?' +
        new URLSearchParams({ run }).toString()
      );
    return '';
  }
  if (
    !href.startsWith('/') ||
    href.startsWith('//') ||
    Array.from(href).some(
      (ch) => ch.charCodeAt(0) < 32 || ch.charCodeAt(0) === 127 || ch.charCodeAt(0) === 92,
    )
  )
    return '';
  const url = new URL(href, window.location.origin);
  if (url.origin !== window.location.origin) return '';
  if (item.kind === 'recipe_run') {
    if (/^\/build\/changesets\/CS-[a-f0-9]{24}$/.test(href)) return href;
    if (
      /^\/build\/intake\?run=RCP-[a-f0-9]{24}$/.test(href) &&
      url.searchParams.get('run') === (item.run_id || item.id)
    )
      return href;
  }
  if (
    item.kind === 'agent_run' &&
    /^\/(?:apply\/assistant|build\/(?:assistant|scenarios\/[^/]+\/assistant))$/.test(url.pathname)
  )
    return href;
  if (
    !/^\/(?:skill-development|applications|briefing|materials|experience|projects|tasks|authority|assets|datasets)(?:\/|$)/.test(
      url.pathname,
    )
  )
    return '';
  if (pageKinds.has(item.kind)) {
    url.searchParams.set('harness_run', item.run_id || item.id);
    if (item.kind === 'placement_suggest') url.searchParams.set('placement', '1');
  }
  return url.pathname + url.search + url.hash;
}
export function BackgroundWork() {
  const person = useSessionStore((v) => v.session),
    loc = useLocation(),
    ref = useRef<HTMLDetailsElement>(null);
  const key = person?.user.id + '|' + person?.workspace.tenant_id;
  const request = useQuery({
    queryKey: ['r8-background', key],
    queryFn: ({ signal }) => read<{ items: HarnessActivityItem[] }>('activity', signal),
    enabled: Boolean(person && !person.workspace.readonly),
    refetchInterval: 15000,
    retry: false,
  });
  const reload = request.refetch;
  useEffect(() => {
    const refresh = () => {
      if (person && !person.workspace.readonly) void reload();
    };
    const events = [
      'ontology:harness-runs-changed',
      'ontology:harness-runs-updated',
      'ontology:harness-run-started',
    ];
    events.forEach((event) => window.addEventListener(event, refresh));
    return () => events.forEach((event) => window.removeEventListener(event, refresh));
  }, [reload, person]);
  useEffect(() => {
    function close(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) ref.current.open = false;
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && ref.current?.open) {
        ref.current.open = false;
        ref.current.querySelector('summary')?.focus();
      }
    };
    document.addEventListener('click', close);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('click', close);
      document.removeEventListener('keydown', escape);
    };
  }, []);
  const items = request.data?.items || [],
    count = items.filter((r) => ['queued', 'running', 'retry', 'waiting_user'].includes(r.status)).length;
  return (
    <details ref={ref} className={s.activity} data-background-work>
      <summary aria-label={c.r8_activity}>
        <ListTodo aria-hidden size={17} />
        {c.r8_activity}
        {count > 0 && ' · ' + count}
      </summary>
      <div className={s.pop}>
        <header>
          <h2>{c.r8_my_activity}</h2>
          <Button
            size="small"
            aria-label={c.r8_refresh_tasks}
            onClick={() => void reload()}
            icon={<RefreshCw size={14} />}
          />
        </header>
        {request.error ? (
          <p role="alert">{request.error.message}</p>
        ) : !items.length ? (
          <p>{c.r8_no_activity}</p>
        ) : (
          <ul>
            {items.map((item) => {
              let href = activityHref(item);
              if (!href)
                return (
                  <li key={item.id}>
                    {item.title} · {labels[item.status] || item.status}
                  </li>
                );
              const current = new URLSearchParams(loc.search).get('harness_run');
              if (current === item.id && pageKinds.has(item.kind))
                href = loc.pathname + loc.search + loc.hash;
              return (
                <li key={item.id}>
                  <Link
                    to={href}
                    onClick={() => {
                      if (ref.current) ref.current.open = false;
                      if (pageKinds.has(item.kind))
                        window.dispatchEvent(
                          new CustomEvent('ontology:harness-run-started', { detail: { run: item } }),
                        );
                    }}
                  >
                    <strong>{item.title}</strong>
                    <span>{item.message || labels[item.status] || item.status}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </details>
  );
}
