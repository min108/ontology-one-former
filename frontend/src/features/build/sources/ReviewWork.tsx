import { Alert, Button, Input } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ConfirmCard, FoldRow } from '../../../ui';
import { c, invoke, useRead } from '../../ontology/objects/model';
import { useLifetime } from '../shared';
import s from '../Build.module.css';

type Item = { id: string; title: string };
type Mapping = Item & { source_id: string; source: string; version: number; can_review: boolean };
type Work = {
  proposals: (Item & { items: Item[] })[];
  mappings: Mapping[];
  bindings: (Item & { object_type: string })[];
  tasks: (Item & { scenario_id: string })[];
};
export function ReviewWork({ onSelect }: { onSelect: (id: string) => void }) {
  const result = useRead<Work>('review.work', {}),
    life = useLifetime();
  const [selected, setSelected] = useState<{ map: Mapping; decision: 'publish' | 'reject' }>(),
    [reason, setReason] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  if (!result.data) return result.error ? <Alert type="error" title={result.error.message} /> : null;
  const { proposals, mappings, bindings, tasks } = result.data,
    total = proposals.length + mappings.length + bindings.length + tasks.length;
  async function decide() {
    if (!selected || !reason.trim() || busy) return;
    setBusy(true);
    setError('');
    const signal = life.current?.signal;
    try {
      await invoke(
        'review.mapping_decide',
        {
          source_id: selected.map.source_id,
          mapping_id: selected.map.id,
          version: selected.map.version,
          decision: selected.decision,
          reason,
        },
        signal,
      );
      if (!signal?.aborted) {
        setSelected(undefined);
        setReason('');
        await result.refetch();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  if (!total) return null;
  return (
    <section className={s.card}>
      <FoldRow title={c.r6_other_reviews} summary={total}>
        {proposals.map((p) => (
          <div key={p.id}>
            <h3>{p.title}</h3>
            {p.items.map((i) => (
              <Button key={i.id} type="link" onClick={() => onSelect(i.id)}>
                {i.title}
              </Button>
            ))}
          </div>
        ))}
        {bindings.map((b) => (
          <p key={b.id}>
            <Link to={'/ontology/objects/' + b.object_type}>
              {b.title} · {c.r5_object_sources}
            </Link>
          </p>
        ))}
        {tasks.map((t) => (
          <p key={t.id}>
            <Link to={'/build/scenarios/' + t.scenario_id + '/tasks/' + t.id}>{t.title}</Link>
          </p>
        ))}
        {mappings.map((m) => (
          <div key={m.id}>
            <h3>{m.title}</h3>
            <Link to={'/data-sources/' + m.source_id}>{m.source}</Link>
            {m.can_review && (
              <div className={s.actions}>
                {(['publish', 'reject'] as const).map((d) => (
                  <Button
                    key={d}
                    onClick={() => {
                      setSelected({ map: m, decision: d });
                      setReason('');
                    }}
                  >
                    {d === 'publish' ? c.r6_task_approve : c.r6_task_return}
                  </Button>
                ))}
              </div>
            )}
          </div>
        ))}
        {selected && (
          <>
            <label>
              {c.r6_handling_reason}
              <Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
            </label>
            {reason.trim() && (
              <ConfirmCard
                level="L3"
                summary={selected.map.title}
                impact={c.r6_mapping_review_effect}
                confirmLabel={c.r6_confirm_action}
                busy={busy}
                onCancel={() => setSelected(undefined)}
                onConfirm={() => void decide()}
              />
            )}
          </>
        )}
        {error && <Alert type="error" role="alert" title={error} />}
      </FoldRow>
    </section>
  );
}
