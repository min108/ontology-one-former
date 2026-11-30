import { Button, Space } from 'antd';
import { useState } from 'react';
import type { SourcePosition } from '../../../api/generated/types';
import SourcePositionPicker from './SourcePositionPicker';
import { Link, useSearchParams } from 'react-router-dom';
import {
  c,
  choices,
  Field,
  labels,
  Operation,
  Pick,
  sourceLink,
  statusText,
  type Matter,
  type Props,
} from './shared';
import styles from '../Build.module.css';
export default function Matters({ data, canEdit, canReview, reload }: Props) {
  const [params, setParams] = useSearchParams();
  const linked = data.evidence.find((item) => item.id === params.get('evidence'));
  const focus = params.get('matter') ?? linked?.payload.matter_id ?? '';
  const [dialog, setDialog] = useState(canReview && linked ? 'evidence' : ''),
    [id, setId] = useState(linked?.id ?? ''),
    [title, setTitle] = useState(''),
    [finding, setFinding] = useState(''),
    [description, setDescription] = useState(''),
    [sourceNote, setSourceNote] = useState(''),
    [conclusion, setConclusion] = useState(''),
    [note, setNote] = useState(linked?.payload.note ?? ''),
    [decision, setDecision] = useState(linked?.payload.review_state ?? 'checked'),
    [source, setSource] = useState<string[]>([]),
    [stance, setStance] = useState('supports'),
    [position, setPosition] = useState<SourcePosition>();
  const matter = data.matters.find((v) => v.id === id),
    evidence = data.evidence.find((v) => v.id === id),
    selected = data.materials.find((v) => v.id === source[0]);
  const key = { project_id: data.project.id };
  const close = () => {
    setDialog('');
    if (params.has('evidence')) {
      const next = new URLSearchParams(params);
      next.delete('evidence');
      setParams(next, { replace: true });
    }
  };
  const edit = (m?: Matter) => {
    setId(m?.id ?? '');
    setTitle(m?.title ?? '');
    setFinding(m?.payload.original_finding ?? '');
    setDescription(m?.payload.description ?? '');
    setSourceNote(m?.payload.original_source_note ?? '');
    setConclusion(m?.payload.original_conclusion ?? '');
    setDialog('edit');
  };
  return (
    <section className={styles.card}>
      <h2>{c.mattersStep}</h2>
      {canEdit && <Button onClick={() => edit()}>{c.newMatter}</Button>}
      {!data.matters.length && <p>{c.noRecords}</p>}
      {!!focus && <Link to="?panel=matters">{c.allRecords}</Link>}
      {data.matters
        .filter((m) => !focus || m.id === focus)
        .map((m) => (
          <article key={m.id}>
            <h3>{m.title}</h3>
            <p>
              {[
                m.payload.description,
                m.payload.original_finding,
                m.payload.original_source_note,
                m.payload.original_conclusion,
                m.payload.review_note,
              ]
                .filter(Boolean)
                .join(' · ')}
            </p>
            <p>{statusText(m.payload.review_state)}</p>
            {canEdit && (
              <Link
                to={
                  '/materials?' +
                  new URLSearchParams({ upload: '1', project_id: data.project.id, matter_id: m.id })
                }
              >
                {c.attachToMatter}
              </Link>
            )}
            <Space wrap>
              {canEdit && (
                <>
                  <Button onClick={() => edit(m)}>{c.recheck}</Button>
                  <Button
                    onClick={() => {
                      setId(m.id);
                      setSource([]);
                      setPosition(undefined);
                      setNote('');
                      setStance('supports');
                      setDialog('source');
                    }}
                  >
                    {c.registerEvidence}
                  </Button>
                </>
              )}
              {canReview && (
                <Button
                  onClick={() => {
                    setId(m.id);
                    setDecision('checked');
                    setNote('');
                    setDialog('review');
                  }}
                >
                  {c.confirmMatter}
                </Button>
              )}
            </Space>
            <ul>
              {data.evidence
                .filter((e) => e.payload.matter_id === m.id)
                .map((e) => (
                  <li key={e.id}>
                    <Link to={sourceLink(e.payload.source_ref)}>{e.payload.source_ref.quote || e.title}</Link>{' '}
                    · {data.stances[e.payload.stance]} · {statusText(e.payload.review_state)}
                    {e.payload.note && <p>{e.payload.note}</p>}
                    {canReview && (
                      <Button
                        onClick={() => {
                          setId(e.id);
                          setDecision('confirmed');
                          setNote('');
                          setDialog('evidence');
                        }}
                      >
                        {c.checkEvidence}
                      </Button>
                    )}
                  </li>
                ))}
            </ul>
          </article>
        ))}
      {dialog === 'edit' && (
        <Operation
          title={c.newMatter}
          capability="special.save_matter"
          input={{
            ...key,
            ...(matter ? { matter_id: id, version: matter.version } : {}),
            title,
            description,
            original_source_note: sourceNote,
            original_finding: finding,
            original_conclusion: conclusion,
          }}
          valid={Boolean(title.trim())}
          after={reload}
          onClose={close}
        >
          <Field name={c.matter} value={title} onChange={setTitle} />
          <Field multiline name={c.workRange} value={description} onChange={setDescription} />
          <Field multiline name={c.sourceNote} value={sourceNote} onChange={setSourceNote} />
          <Field multiline name={c.finding} value={finding} onChange={setFinding} />
          <Field multiline name={c.conclusion} value={conclusion} onChange={setConclusion} />
        </Operation>
      )}
      {dialog === 'source' && (
        <Operation
          title={c.registerEvidence}
          capability="special.save_evidence"
          input={{
            ...key,
            matter_id: id,
            source_ref: position,
            stance,
            note,
          }}
          valid={Boolean(
            position &&
            (selected?.kind === 'dataset'
              ? position.row_no && position.column_name
              : (position.quote?.trim().length ?? 0) >= 4),
          )}
          after={reload}
          onClose={close}
        >
          <Pick
            name={c.chooseSource}
            values={source}
            onChange={(ids) => {
              setSource(ids);
              setPosition(undefined);
            }}
            options={choices(data.materials)}
          />
          {selected && (
            <SourcePositionPicker
              key={selected.id}
              project={data.project.id}
              material={selected}
              value={position}
              onChange={setPosition}
            />
          )}
          <Pick
            name={c.stance}
            values={[stance]}
            options={labels(data.stances)}
            onChange={(v) => setStance(v[0] ?? 'supports')}
          />
          <Field name={c.note} value={note} onChange={setNote} />
        </Operation>
      )}
      {(dialog === 'review' || dialog === 'evidence') && (
        <Operation
          title={dialog === 'review' ? c.confirmMatter : c.checkEvidence}
          capability={dialog === 'review' ? 'special.review_matter' : 'special.review_evidence'}
          input={
            dialog === 'review'
              ? { ...key, matter_id: id, version: matter?.version, review_state: decision, review_note: note }
              : { ...key, evidence_id: id, version: evidence?.version, review_state: decision, note }
          }
          valid={Boolean(note.trim())}
          after={reload}
          onClose={close}
        >
          <Pick
            name={c.result}
            values={[decision]}
            options={(dialog === 'review'
              ? ['checked', 'excluded', 'needs_more', 'pending']
              : ['confirmed', 'excluded', 'pending']
            ).map((value) => ({ value, label: statusText(value) }))}
            onChange={(v) => setDecision(v[0] ?? 'pending')}
          />
          <Field name={c.reviewNote} value={note} onChange={setNote} multiline />
        </Operation>
      )}
    </section>
  );
}
