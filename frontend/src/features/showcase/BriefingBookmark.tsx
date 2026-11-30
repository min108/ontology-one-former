import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useHarnessResultRestore } from '@legacy/components/LegacyHarnessConversation';
import Markdown from '@legacy/components/Markdown';
import { useScopeStore } from '../../state/scope';
import { useSessionStore } from '../../state/session';
import { terms } from '../../i18n/zh-CN';
import { ReaderContent } from '../home/ReaderHome';
import { PageLayout, PageHeader } from '../../ui';
import styles from '../home/Home.module.css';
import Showcase from './Showcase';

type Source = { title?: string; excerpt?: string; href?: string };
type Answer = { question: string; answer: string; warning?: string; citations: Source[] };

function RestoredAnswer() {
  const [answer, setAnswer] = useState<Answer>();
  useHarnessResultRestore('ai_ask', (result, run) => {
    if (typeof result?.answer === 'string') {
      setAnswer({
        question: run.instruction || terms.labels.r3_main_source_check,
        answer: result.answer,
        warning:
          typeof result.warning === 'string'
            ? result.warning.replace(/Harness/g, terms.labels.r12_historical_actor)
            : undefined,
        citations: Array.isArray(result.citations)
          ? result.citations.filter((row: Source) => row && typeof row === 'object')
          : [],
      });
    }
  });
  if (!answer) return null;
  return (
    <section className={styles.card}>
      <h2>{answer.question}</h2>
      <Markdown content={answer.answer} />
      {answer.warning && <p>{answer.warning}</p>}
      {answer.citations.map((source, index) => (
        <blockquote key={index}>
          <strong>{source.title}</strong>
          <p>{source.excerpt}</p>
          {typeof source.href === 'string' &&
            /^\/(?:assets|materials)\//.test(source.href) &&
            !source.href.includes('\\') && <Link to={source.href}>{terms.labels.r3_main_source_check}</Link>}
        </blockquote>
      ))}
    </section>
  );
}

export default function BriefingBookmark() {
  const session = useSessionStore((s) => s.session);
  const { tenantId, scopeKey } = useScopeStore();
  const { search } = useLocation();
  if (!session || !tenantId || tenantId !== session.workspace.tenant_id) return null;
  const run = new URLSearchParams(search).get('harness_run');
  if (session.demo && !run) return <Showcase />;
  const scope = { userId: session.user.id, tenantId, scopeKey };
  return (
    <PageLayout variant="workbench" header={<PageHeader title={terms.labels.home_briefing} />}>
      <ReaderContent key={JSON.stringify(scope)} scope={scope}>
        {run && <RestoredAnswer key={run} />}
      </ReaderContent>
    </PageLayout>
  );
}
