import { Button } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api as requestPageData } from '../../api/client';
import { useSessionStore } from '../../state/session';
import { terms } from '../../i18n/zh-CN';
import { legacyBusinessSummary } from '@legacy/components/LegacyHarnessConversation';
import { labels } from './model';
import s from './Activity.module.css';
const c = terms.labels;
type Result = {
  id: string;
  kind: string;
  title: string;
  status: string;
  stage: string;
  message: string;
  instruction?: string;
  events?: { seq: number; stage: string }[];
  result?: unknown;
};
export function usePageRun() {
  const location = useLocation(),
    [id, setId] = useState('');
  const fromUrl = new URLSearchParams(location.search).get('harness_run') || '';
  useEffect(() => {
    setId(fromUrl);
  }, [fromUrl, location.pathname]);
  useEffect(() => {
    const arrive = (e: Event) => {
      const id = (e as CustomEvent).detail?.run?.id;
      if (typeof id === 'string') setId(id);
    };
    const clear = () => setId('');
    window.addEventListener('ontology:harness-run-started', arrive);
    window.addEventListener('ontology:scope-cleared', clear);
    return () => {
      window.removeEventListener('ontology:harness-run-started', arrive);
      window.removeEventListener('ontology:scope-cleared', clear);
    };
  }, []);
  return /^[a-f0-9]{32}$/.test(id) ? id : '';
}
export function PageResult({ id, close }: { id: string; close: () => void }) {
  const session = useSessionStore((v) => v.session),
    [error, setError] = useState('');
  const query = useQuery({
    queryKey: ['r8-page-result', session?.user.id, session?.workspace.tenant_id, id],
    queryFn: ({ signal }) => requestPageData<Result>('/harness/runs/' + encodeURIComponent(id), { signal }),
    retry: false,
    refetchInterval: (q) =>
      q.state.data && ['running', 'queued', 'cancelling'].includes(q.state.data.status) ? 1200 : false,
  });
  const run = query.data;
  const stop = async () => {
    try {
      await requestPageData('/harness/runs/' + encodeURIComponent(id) + '/cancel', {
        method: 'POST',
        body: JSON.stringify({}),
      });
      await query.refetch();
      window.dispatchEvent(new Event('ontology:harness-runs-changed'));
    } catch (e) {
      setError(e instanceof Error ? e.message : c.r2_failure);
    }
  };
  return (
    <section role="region" aria-label={c.r8_page_result} className={s.receipt}>
      <header>
        <h2>{run?.title || c.r8_page_result}</h2>
        <Button size="small" aria-label={c.r8_close_result} onClick={close}>
          {c.r8_collapse}
        </Button>
      </header>
      {query.error || error ? (
        <p role="alert">{error || query.error?.message}</p>
      ) : (
        run && (
          <>
            <p>{run.instruction}</p>
            <p role="status">{run.status === 'cancelled' ? c.r8_cancelled : run.message}</p>
            <ol>
              {(run.events || []).map((e) => (
                <li key={e.seq}>{labels[e.stage] || c.r8_processing}</li>
              ))}
            </ol>
            {['running', 'queued', 'cancelling'].includes(run.status) && (
              <Button onClick={() => void stop()}>{c.r8_stop}</Button>
            )}
            {run.status === 'completed' && <p>{legacyBusinessSummary(run)}</p>}
          </>
        )
      )}
    </section>
  );
}
