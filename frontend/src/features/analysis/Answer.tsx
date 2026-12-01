import { useState } from 'react';
import { Button, Input } from 'antd';
import { Link } from 'react-router-dom';
import { c, useWorkAction } from '../build/workbenches/shared';
import { FeedbackForm } from './Feedback';
import { analysisHref } from './AnalysisPage';
import type { Run } from '../assistant/model';
import s from '../build/Build.module.css';

const analysisReceipts = new Set([
  'object.query',
  'object.aggregate',
  'rule.evaluate',
  'metric.evaluate',
  'semantic.search',
  'object.traverse',
]);

export function Answer({ run, cid }: { run: Run; cid: string }) {
  const answer = run.answer,
    req = useWorkAction(),
    [question, setQuestion] = useState(''),
    [saved, setSaved] = useState(false);
  if (!answer) return null;
  const tables = run.receipts.filter(
    (v) => v.status !== 'unavailable' && v.capability && analysisReceipts.has(v.capability),
  );
  const basis = tables[0];
  const handle = run.receipts.find((v) => v.status !== 'unavailable' && typeof v.summary?.handle === 'string')
    ?.summary?.handle;
  const href =
    typeof handle === 'string'
      ? analysisHref(cid, 'handle', handle)
      : basis
        ? analysisHref(cid, 'receipt', basis.id)
        : '';
  return (
    <article className={s.card} aria-label={c.r9_answer}>
      <h3>{c.r9_conclusion}</h3>
      <p>{answer.conclusion}</p>
      <h3>{c.r9_facts}</h3>
      {answer.facts.length ? (
        <ul>
          {answer.facts.map((f, i) => (
            <li key={i}>
              {f.subject && <>{f.subject} · </>}
              {f.label} · {f.display_amount ?? String(f.value) + (f.unit || '')}
              {f.receipt_id && tables.some((receipt) => receipt.id === f.receipt_id) && (
                <>
                  {' '}
                  <Link to={analysisHref(cid, 'receipt', f.receipt_id)}>{c.r9_basis_query}</Link>
                </>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>{c.r9_empty}</p>
      )}
      {!!answer.row_locations?.length && (
        <ul aria-label={c.r5_source_row}>
          {answer.row_locations.map((row) => (
            <li key={row.receipt_id + row.href}>
              {row.outcome && <>{row.outcome} · </>}
              <Link to={row.href}>
                {row.sheet} · {c.r5_source_row} {row.source_row}
              </Link>
            </li>
          ))}
        </ul>
      )}
      <h3>{c.r9_basis}</h3>
      {answer.excerpts?.map((excerpt) => (
        <figure key={excerpt.receipt_id + excerpt.href}>
          <blockquote>{excerpt.text}</blockquote>
          <figcaption>
            <Link to={excerpt.href}>
              {excerpt.title} · {excerpt.locator} · {c.r3_main_view_original}
            </Link>
          </figcaption>
        </figure>
      ))}
      <ul>
        {answer.sources.map((ref) => (
          <li key={ref.receipt_id}>
            {ref.as_of?.slice(0, 16).replace('T', ' ')}{' '}
            {ref.sources
              ?.filter((r) => r.kind === 'entity' || r.kind === 'edition')
              .map((r) => (
                <Link key={r.id} to={r.href || '/ontology/elements/' + encodeURIComponent(r.id)}>
                  {r.title || c.r9_basis_query} · {c.r2_report_version} {r.version}
                </Link>
              ))}
            {tables.some((receipt) => receipt.id === ref.receipt_id) && (
              <Link to={analysisHref(cid, 'receipt', ref.receipt_id)}>{c.r9_open_table}</Link>
            )}
          </li>
        ))}
      </ul>
      <h3>{c.r9_limits}</h3>
      {answer.limitations.map((x) => (
        <p key={x}>{x}</p>
      ))}
      <h3>{c.r9_next}</h3>
      {href && <Link to={href}>{c.r9_make}</Link>}
      <FeedbackForm source={{ conversation_id: cid, run_id: run.id }} />
      {!!answer.sources.length && (
        <details>
          <summary>{c.r9_save_question}</summary>
          <label>
            {c.r9_question}
            <Input value={question} onChange={(e) => setQuestion(e.target.value)} />
          </label>
          <p>{c.r9_question_hint}</p>
          {req.feedback}
          {saved ? (
            <Link to="/apply/events">{c.r9_saved}</Link>
          ) : (
            <Button
              disabled={!question.trim()}
              onClick={() =>
                void req.run(
                  'cq.create_from_answer',
                  {
                    conversation_id: cid,
                    run_id: run.id,
                    receipt_id: answer.sources[0].receipt_id,
                    question,
                  },
                  () => setSaved(true),
                )
              }
            >
              {c.r9_save_question}
            </Button>
          )}
        </details>
      )}
    </article>
  );
}
