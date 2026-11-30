import { Alert, Button, Input, Modal } from 'antd';
import { useState } from 'react';
import { useSessionValue } from '@legacy/navigation';
import { api } from '../../api/client';
import type { JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';
import { fieldText, fields, type RecordData } from './assetRecord';
import { insightLabels } from './assetReading';
import { objectValue } from './DraftField';
const c = terms.labels;
type Chapter = Record<string, JsonValue> & { id: string; title: string; content: string };
type Changes = {
  title: string;
  summary: string;
  domain: string;
  reason: string;
  fields: Record<string, string>;
  chapters: Chapter[];
};
export function AssetRecordEditor({
  record,
  onClose,
  onSave,
}: {
  record: RecordData;
  onClose: () => void;
  onSave: (place: boolean) => void;
}) {
  const life = useLifetime(),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false);
  const structured = objectValue(record.payload.structured_insights);
  const original = Array.isArray(record.payload.article_sections)
    ? record.payload.article_sections.map((v, i) => {
        const r = objectValue(v);
        return {
          ...r,
          id: String(r.id ?? 'chapter-' + (i + 1)),
          title: fieldText(r.title),
          content: fieldText(r.content),
        };
      })
    : [];
  const identity = useBuildIdentity();
  const key = 'asset-business-edit-' + JSON.stringify([identity.key, record.id, record.version]);
  const initial: Changes = {
    title: record.title,
    summary: record.summary ?? '',
    domain: record.domain ?? '',
    reason: '',
    fields: {},
    chapters: original,
  };
  const [form, setForm] = useSessionValue<Changes>(key, initial);
  const update = (v: Partial<Changes>) => setForm((previous) => ({ ...previous, ...v }));
  const article = record.kind === 'knowledge';
  const descriptors = fields[record.kind] ?? [['content', c.r4a1_legacy_content]];
  const extra = article ? Object.keys(structured).map((k) => ['structured:' + k, insightLabels[k] ?? k]) : [];
  const inputs = [
    ...descriptors.filter(
      ([k]) => !((original.length || Object.keys(structured).length) && article && k === 'content'),
    ),
    ...extra,
  ];
  const source = (k: string) => (k.startsWith('structured:') ? structured[k.slice(11)] : record.payload[k]);
  const isAsset = ['data', 'rule', 'skill', 'knowledge'].includes(record.kind);
  async function save(place = false) {
    const signal = life.current?.signal;
    if (busy || signal?.aborted) return;
    if (!form.title.trim() || !form.reason.trim()) {
      setError(c.r12_asset_missing_reason);
      return;
    }
    if (article && form.chapters.some((ch) => !ch.title.trim() || !ch.content.trim())) {
      setError(c.r4bl_invalid_chapter);
      return;
    }
    const changed: Record<string, JsonValue> = {};
    const insights = { ...structured };
    for (const [k, text] of Object.entries(form.fields)) {
      const previous = source(k);
      if (text === fieldText(previous)) continue;
      const value = Array.isArray(previous)
        ? text
            .split('\n')
            .map((t) => t.trim())
            .filter(Boolean)
        : text;
      if (k.startsWith('structured:')) insights[k.slice(11)] = value;
      else changed[k] = value;
    }
    if (JSON.stringify(insights) !== JSON.stringify(structured)) {
      changed.structured_insights = insights;
      changed.content = Object.entries(insights)
        .map(([k, v]) => k + '\n' + fieldText(v))
        .join('\n\n');
    }
    if (article && JSON.stringify(form.chapters) !== JSON.stringify(original)) {
      changed.article_sections = form.chapters;
      changed.content = form.chapters.map((ch) => ch.title + '\n' + ch.content).join('\n\n');
      changed.editor_review_required = true;
    }
    setBusy(true);
    setError('');
    try {
      await api('/entities/' + encodeURIComponent(record.id), {
        method: 'PATCH',
        signal,
        body: JSON.stringify({
          title: form.title.trim(),
          summary: form.summary.trim(),
          domain: form.domain.trim(),
          expected_version: record.version,
          reason: form.reason.trim(),
          record_fields: changed,
        }),
      });
      if (!signal?.aborted) {
        setForm(initial);
        sessionStorage.removeItem('ontology-one-draft-' + key);
        onSave(place);
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <Modal
      open
      title={c.r12_asset_edit_title}
      onCancel={() => !busy && onClose()}
      footer={
        <div className={styles.actions}>
          <Button onClick={onClose} disabled={busy}>
            {c.r4bl_cancel}
          </Button>
          <Button type="primary" loading={busy} onClick={() => void save()}>
            {c.r12_asset_save}
          </Button>
          {isAsset && (
            <Button disabled={busy} onClick={() => void save(true)}>
              {c.r12_asset_place}
            </Button>
          )}
        </div>
      }
    >
      <div className={styles.stack}>
        <label>
          {c.r12_asset_name}
          <Input
            aria-label={c.r12_asset_name}
            value={form.title}
            onChange={(e) => update({ title: e.target.value })}
          />
        </label>
        <label>
          {c.r12_asset_description}
          <Input.TextArea
            aria-label={c.r12_asset_description}
            value={form.summary}
            onChange={(e) => update({ summary: e.target.value })}
          />
        </label>
        <label>
          {c.r12_asset_domain}
          <Input
            aria-label={c.r12_asset_domain}
            value={form.domain}
            onChange={(e) => update({ domain: e.target.value })}
          />
        </label>
        {inputs.map(([k, label]) => {
          const v = source(k);
          return (
            <label key={k}>
              {label}
              <Input.TextArea
                aria-label={label}
                readOnly={
                  typeof v === 'object' &&
                  v !== null &&
                  (!Array.isArray(v) || v.some((x) => typeof x === 'object'))
                }
                value={form.fields[k] ?? fieldText(v)}
                onChange={(e) => update({ fields: { ...form.fields, [k]: e.target.value } })}
              />
            </label>
          );
        })}
        {article && (
          <>
            <h3>{c.r12_asset_chapters}</h3>
            {form.chapters.map((ch, i) => (
              <section key={ch.id}>
                <label>
                  {c.r12_asset_chapter_name} {i + 1}
                  <Input
                    aria-label={c.r12_asset_chapter_name + ' ' + (i + 1)}
                    value={ch.title}
                    onChange={(e) =>
                      update({
                        chapters: form.chapters.map((r, k) =>
                          k === i ? { ...r, title: e.target.value, manually_edited: true } : r,
                        ),
                      })
                    }
                  />
                </label>
                <label>
                  {c.r12_asset_chapter_body} {i + 1}
                  <Input.TextArea
                    aria-label={c.r12_asset_chapter_body + ' ' + (i + 1)}
                    value={ch.content}
                    onChange={(e) =>
                      update({
                        chapters: form.chapters.map((r, k) =>
                          k === i ? { ...r, content: e.target.value, manually_edited: true } : r,
                        ),
                      })
                    }
                  />
                </label>
                <Button onClick={() => update({ chapters: form.chapters.filter((_, k) => k !== i) })}>
                  {c.r12_asset_section_remove}
                </Button>
              </section>
            ))}
            <Button
              onClick={() =>
                update({ chapters: [...form.chapters, { id: crypto.randomUUID(), title: '', content: '' }] })
              }
            >
              {c.r12_asset_section_add}
            </Button>
          </>
        )}
        <label>
          {c.r12_asset_reason}
          <Input.TextArea
            aria-label={c.r12_asset_reason}
            value={form.reason}
            onChange={(e) => update({ reason: e.target.value })}
          />
        </label>
        {error && <Alert role="alert" type="error" title={error} />}
      </div>
    </Modal>
  );
}
