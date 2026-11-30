import { Button, Space } from 'antd';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useResource } from '../../admin/shared';
import { terms } from '../../../i18n/zh-CN';
import {
  c,
  choices,
  Field,
  Operation,
  Pick,
  sourceLink,
  statusText,
  type Candidate,
  type Props,
  type Ref,
} from './shared';
import styles from '../Build.module.css';
const kinds = ['knowledge', 'rule', 'data', 'skill'] as const;
function sourcePosition(ref: Ref) {
  return {
    source_id: ref.source_id,
    matter_id: ref.matter_id || undefined,
    evidence_id: ref.evidence_id || undefined,
    source_version: ref.source_version,
    anchor_id: ref.anchor_id,
    chunk_id: ref.chunk_id || undefined,
    quote: ref.quote,
    row_no: ref.row_no,
    column_name: ref.column_name,
  };
}
export default function Candidates({ data, canEdit, reload, proposal }: { proposal: string } & Props) {
  const [dialog, setDialog] = useState(''),
    [entry, setEntry] = useState<Candidate>(),
    [title, setTitle] = useState(''),
    [content, setContent] = useState(''),
    [kind, setKind] = useState('knowledge'),
    [refs, setRefs] = useState<string[]>([]),
    [matterIds, setMatters] = useState<string[]>([]),
    [note, setNote] = useState(''),
    [owner, setOwner] = useState(''),
    [target, setTarget] = useState<string[]>([]),
    [reuse, setReuse] = useState(false),
    [assetSearch, searchAssets] = useState(''),
    [asset, setAsset] = useState<string[]>([]),
    [boundary, setBoundary] = useState(''),
    [questions, setQuestions] = useState(''),
    [selected, setSelected] = useState<string[]>([]);
  const key = { project_id: data.project.id, version: data.project.version };
  const [params, setParams] = useSearchParams();
  const stateFilter = params.get('candidate_state') ?? '',
    kindFilter = params.get('candidate_kind') ?? '';
  const assets = useResource<{
    items: { id: string; title: string; payload?: { active_asset?: boolean } }[];
  }>(
    '/entities?' + new URLSearchParams({ kind: entry?.kind ?? 'knowledge', page_size: '30', q: assetSearch }),
    dialog === 'adopt' && reuse,
  );
  const items = data.candidates.filter(
    (x) =>
      (!proposal || x.changeset_id === proposal) &&
      (!stateFilter || x.status === stateFilter) &&
      (!kindFilter || x.kind === kindFilter),
  );
  function filter(key: string, value?: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }
  const close = () => setDialog('');
  const pending = data.candidates.filter((x) => !x.changeset_id && x.status === 'pending');
  const edit = (x?: Candidate) => {
    setEntry(x);
    setKind(x?.kind ?? 'knowledge');
    setTitle(x?.title ?? '');
    setContent(x?.content ?? '');
    setBoundary(x?.boundary ?? '');
    setQuestions(x?.questions ?? '');
    setRefs(x?.source_refs.map((_, i) => 'original-' + i) ?? []);
    setMatters(x?.matter_ids ?? []);
    setDialog('edit');
  };
  const decision = (x: Candidate, action: string) => {
    setEntry(x);
    setNote('');
    setOwner('');
    setTarget([]);
    setReuse(false);
    setAsset([]);
    searchAssets('');
    setContent('');
    setDialog(action);
  };
  const originals = (entry?.source_refs ?? []).map((ref, i) => ({ value: 'original-' + i, ref }));
  const available = [
    ...originals.filter(
      ({ ref }) =>
        (!ref.matter_id || matterIds.includes(ref.matter_id)) &&
        (!ref.evidence_id ||
          data.evidence.some((e) => e.id === ref.evidence_id && e.payload.review_state !== 'excluded')),
    ),
    ...data.evidence
      .filter(
        (e) =>
          matterIds.includes(e.payload.matter_id) &&
          e.payload.review_state !== 'excluded' &&
          !originals.some(
            ({ ref }) => ref.evidence_id === e.id && ref.anchor_id === e.payload.source_ref.anchor_id,
          ),
      )
      .map((e) => ({
        value: e.id,
        ref: { ...e.payload.source_ref, matter_id: e.payload.matter_id, evidence_id: e.id },
      })),
  ];
  const evidenceRefs = available
    .filter((option) => refs.includes(option.value))
    .map((option) => sourcePosition(option.ref));
  return (
    <section className={styles.card}>
      <h2>{proposal ? c.proposal : c.reviewStep}</h2>
      {proposal && <Link to="?panel=review">{c.allRecords}</Link>}
      <Space wrap>
        {canEdit && <Button onClick={() => edit()}>{c.addManual}</Button>}
        {canEdit && pending.length > 0 && (
          <Button
            onClick={() => {
              setSelected([]);
              setDialog('proposal');
            }}
          >
            {c.proposal}
          </Button>
        )}
      </Space>
      {data.candidates.length > 0 && (
        <Space wrap>
          <Pick
            name={c.result}
            values={stateFilter ? [stateFilter] : []}
            options={['pending', 'adopted', 'deferred', 'merged', 'rejected'].map((v) => ({
              value: v,
              label: statusText(v),
            }))}
            onChange={([v]) => filter('candidate_state', v)}
          />
          <Pick
            name={c.kindCandidate}
            values={kindFilter ? [kindFilter] : []}
            options={kinds.map((v) => ({ value: v, label: terms.kinds[v] }))}
            onChange={([v]) => filter('candidate_kind', v)}
          />
        </Space>
      )}
      {!items.length && <p>{c.noRecords}</p>}
      {items.map((x) => (
        <article key={x.id}>
          <h3>{x.title}</h3>
          <p>
            {statusText(x.status)} · {statusText(x.mode ?? 'manual')}
          </p>
          <p>{x.content}</p>
          {x.boundary && <p>{x.boundary}</p>}
          {x.questions && (
            <p>
              {c.question} · {x.questions}
            </p>
          )}
          {x.matter_ids.map((id) => (
            <Link key={id} to={'?' + new URLSearchParams({ panel: 'matters', matter: id })}>
              {data.matters.find((m) => m.id === id)?.title}
            </Link>
          ))}
          {x.review_note && (
            <p>
              {x.review_note} {x.followup_owner}
            </p>
          )}
          <ul>
            {x.source_refs.map((r, i) => (
              <li key={i}>
                <Link to={sourceLink(r)}>{r.quote}</Link>
              </li>
            ))}
          </ul>
          {x.entity_id && <Link to={'/assets/' + encodeURIComponent(x.entity_id)}>{c.asset}</Link>}
          {!proposal && x.changeset_id && (
            <Link to={'/build/changesets/' + encodeURIComponent(x.changeset_id)}>{c.proposal}</Link>
          )}
          {canEdit && x.status !== 'adopted' && (
            <Space wrap>
              <Button onClick={() => edit(x)}>{c.recheck}</Button>
              {(x.status === 'pending' ? ['adopt', 'reject', 'merge', 'defer'] : ['restore']).map((a) => (
                <Button key={a} onClick={() => decision(x, a)}>
                  {statusText(a)}
                </Button>
              ))}
            </Space>
          )}
        </article>
      ))}
      {dialog === 'edit' && (
        <Operation
          title={c.addManual}
          capability="special.save_candidate"
          input={{
            ...key,
            ...(entry ? { candidate_id: entry.id } : {}),
            title,
            content,
            boundary,
            questions,
            kind,
            matter_ids: matterIds,
            source_refs: evidenceRefs,
          }}
          valid={Boolean(
            title.trim() && content.trim().length >= 10 && matterIds.length && evidenceRefs.length,
          )}
          after={reload}
          onClose={close}
        >
          <Pick
            name={c.kindCandidate}
            values={[kind]}
            options={kinds.map((value) => ({ value, label: terms.kinds[value] }))}
            onChange={(v) => setKind(v[0] ?? 'knowledge')}
          />
          <Field name={c.name} value={title} onChange={setTitle} />
          <Field name={c.summary} value={content} onChange={setContent} multiline />
          <Field name={c.scope} value={boundary} onChange={setBoundary} />
          <Field name={c.question} value={questions} onChange={setQuestions} />
          <Pick
            name={c.chooseMatters}
            multiple
            values={matterIds}
            options={choices(data.matters)}
            onChange={setMatters}
          />
          <Pick
            name={c.chooseEvidence}
            multiple
            values={available.filter((option) => refs.includes(option.value)).map((option) => option.value)}
            options={available.map(({ value, ref }) => ({
              value,
              label: [data.materials.find((m) => m.id === ref.source_id)?.title, ref.quote]
                .filter(Boolean)
                .join(' · '),
            }))}
            onChange={setRefs}
          />
        </Operation>
      )}
      {dialog === 'proposal' && (
        <Operation
          title={c.proposal}
          capability="special.form_proposal"
          input={{ ...key, candidate_ids: selected }}
          valid={selected.length > 0}
          after={reload}
          onClose={close}
        >
          <Pick
            name={c.reviewCandidates}
            multiple
            values={selected}
            options={choices(pending)}
            onChange={setSelected}
          />
        </Operation>
      )}
      {entry && dialog && !['edit', 'proposal'].includes(dialog) && (
        <Operation
          title={statusText(dialog)}
          capability="special.decide_candidate"
          input={{
            ...key,
            candidate_id: entry.id,
            action: dialog,
            reason: note,
            ...(dialog === 'adopt' && reuse ? { existing_asset_id: asset[0] } : {}),
            ...(dialog === 'defer' ? { followup_owner: owner } : {}),
            ...(dialog === 'merge' ? { target_id: target[0], merged_content: content } : {}),
          }}
          valid={Boolean(
            note.trim() &&
            (dialog !== 'adopt' || !reuse || asset.length) &&
            (dialog !== 'defer' || owner.trim()) &&
            (dialog !== 'merge' || (target[0] && content.trim().length >= 10)),
          )}
          after={reload}
          onClose={close}
        >
          <p>{entry.title}</p>
          {dialog === 'adopt' && (
            <>
              <Pick
                name={c.disposition}
                values={[reuse ? 'reuse' : 'new']}
                options={[
                  { value: 'new', label: c.newDraft },
                  { value: 'reuse', label: c.matchAsset },
                ]}
                onChange={([v]) => {
                  setReuse(v === 'reuse');
                  setAsset([]);
                }}
              />
              {reuse && (
                <Pick
                  name={c.matchAsset}
                  values={asset}
                  onChange={setAsset}
                  onSearch={searchAssets}
                  options={choices(
                    (assets.data?.items ?? []).filter((x) => x.payload?.active_asset !== false),
                  )}
                />
              )}
              {reuse && assets.error && <p role="alert">{assets.error}</p>}
            </>
          )}
          <Field name={c.reason} value={note} onChange={setNote} multiline />
          {dialog === 'defer' && <Field name={c.following} value={owner} onChange={setOwner} />}
          {dialog === 'merge' && (
            <>
              <Pick
                name={c.chooseTarget}
                values={target}
                onChange={setTarget}
                options={choices(
                  data.candidates.filter(
                    (x) =>
                      x.kind === entry.kind && x.id !== entry.id && !['adopted', 'merged'].includes(x.status),
                  ),
                )}
              />
              <Field name={c.summary} value={content} onChange={setContent} multiline />
            </>
          )}
        </Operation>
      )}
    </section>
  );
}
