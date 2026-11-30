import { Alert, Button, Input, Select } from 'antd';
import { useEffect, useState } from 'react';
import { invokeCapability } from '../../api/client';
import type { ElementDetail, ElementDetailResult, ElementUpdate, JsonValue } from '../../api/generated/types';
import { terms } from '../../i18n/zh-CN';
import { registerWorkspaceGuard } from '../../state/workspace-guard';
import { FoldRow } from '../../ui';
import { useLifetime } from '../build/shared';
import { DraftField, enumName, objectValue, type Shape } from './DraftField';
import { RuleDraftFields } from './RuleDraftFields';
import styles from '../build/Build.module.css';

const copy = terms.labels;
const text: Shape = { type: 'string' };
const legacy: Record<string, string[]> = {
  data: ['definition', 'grain', 'unit', 'constraints'],
  rule: ['scope', 'obligation'],
  skill: ['usage_conditions', 'boundary'],
  knowledge: [],
};
const chapters: Shape = {
  type: 'array',
  items: { type: 'object', properties: { title: text, content: text } },
};
const protectedLevels = ['public', 'internal', 'sensitive', 'restricted'] as const;
type Level = (typeof protectedLevels)[number];

export function ElementEditor({
  detail,
  disabled,
  saved,
}: {
  detail: ElementDetail;
  disabled: boolean;
  saved: (message: string) => void;
}) {
  const e = detail.entity,
    life = useLifetime();
  const originalLevel = protectedLevels.find((k) => k === e._meta?.sensitivity) ?? 'internal';
  const [title, setTitle] = useState(e.title),
    [summary, setSummary] = useState(e.summary ?? ''),
    [domain, setDomain] = useState(e.domain ?? '');
  const [level, setLevel] = useState<Level>(originalLevel),
    [changed, setChanged] = useState<Record<string, JsonValue>>({});
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const [validCases, setValidCases] = useState(true),
    [sentenceConfirmed, setSentenceConfirmed] = useState(false);
  const dirty =
    title !== e.title ||
    summary !== (e.summary ?? '') ||
    domain !== (e.domain ?? '') ||
    level !== originalLevel ||
    Object.keys(changed).length > 0;
  const sections = changed.article_sections ?? e.payload.article_sections;
  useEffect(() => registerWorkspaceGuard(() => dirty), [dirty]);
  const properties: Record<string, Shape> = Object.keys(detail.draft_properties ?? {}).length
    ? (detail.draft_properties as Record<string, Shape>)
    : Object.fromEntries((legacy[e.kind] ?? []).map((k) => [k, text]));
  function change(key: string, value: JsonValue) {
    setChanged((prev) => {
      const next = { ...prev };
      if (JSON.stringify(value) === JSON.stringify(e.payload[key])) delete next[key];
      else next[key] = value;
      return next;
    });
  }
  async function save() {
    const signal = life.current?.signal;
    if (busy || disabled || !dirty || !validCases || !title.trim() || signal?.aborted) return;
    const fields = { ...changed };
    if (Array.isArray(fields.article_sections)) {
      const sections = fields.article_sections.map(objectValue);
      if (
        sections.some(
          (s) =>
            typeof s.title !== 'string' ||
            !s.title.trim() ||
            typeof s.content !== 'string' ||
            !s.content.trim(),
        )
      ) {
        setError(copy.r4bl_invalid_chapter);
        return;
      }
      fields.content = sections.map((s) => s.title + '\n' + s.content).join('\n\n');
    }
    const body: ElementUpdate = {
      entity_id: e.id,
      version: e.version,
      title: title.trim(),
      summary: summary.trim(),
      domain: domain.trim(),
      payload_fields: fields,
      ...(sentenceConfirmed && { sentence_confirmed: true }),
      ...(level !== originalLevel && { meta: { sensitivity: level } }),
    };
    setBusy(true);
    setError('');
    try {
      await invokeCapability<ElementDetailResult>('element.update_draft', body, { signal });
      if (!signal?.aborted) saved(copy.r4bl_editor_done);
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <section
      id="element-content-editor"
      tabIndex={-1}
      aria-label={copy.r4bl_edit_general}
      className={styles.card}
    >
      <h2>{copy.r4bl_edit_general}</h2>
      {error && <Alert role="alert" type="error" title={error} />}
      <fieldset disabled={busy || disabled} className={styles.stack}>
        <label className={styles.field}>
          {copy.r4a1_legacy_name}
          <Input value={title} maxLength={250} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className={styles.field}>
          {copy.r4bl_summary}
          <Input.TextArea value={summary} maxLength={16000} onChange={(e) => setSummary(e.target.value)} />
        </label>
        <label className={styles.field}>
          {copy.r4bl_domain}
          <Input value={domain} maxLength={255} onChange={(e) => setDomain(e.target.value)} />
        </label>
        {(!Array.isArray(sections) || !sections.length) && (
          <DraftField
            field="content"
            schema={text}
            value={changed.content ?? e.payload.content}
            change={(v) => change('content', v)}
          />
        )}
        {e.kind === 'knowledge' && (
          <DraftField
            field="article_sections"
            schema={chapters}
            value={changed.article_sections ?? e.payload.article_sections}
            change={(v) => change('article_sections', v)}
          />
        )}
        {Object.keys(properties).length > 0 && (
          <FoldRow
            title={copy.r4bl_show_fields}
            summary={terms.kinds[e.kind as keyof typeof terms.kinds] ?? ''}
          >
            {Object.entries(properties).map(([key, s]) => (
              <DraftField
                key={key}
                field={key}
                schema={s}
                value={changed[key] ?? e.payload[key]}
                change={(v) => change(key, v)}
              />
            ))}
          </FoldRow>
        )}
        {e.kind === 'rule' && (
          <RuleDraftFields
            original={e.payload.judgement}
            confirmed={sentenceConfirmed}
            onConfirm={setSentenceConfirmed}
            onChange={(v, valid) => {
              change('judgement', v);
              setValidCases(valid);
            }}
          />
        )}
        <div className={styles.field}>
          {copy.r4bl_sensitivity}
          <Select
            aria-label={copy.r4bl_sensitivity}
            value={level}
            onChange={setLevel}
            options={protectedLevels.map((v) => ({ value: v, label: enumName(v) }))}
          />
        </div>
        <Button
          type="primary"
          loading={busy}
          disabled={!dirty || !validCases || !title.trim() || disabled}
          onClick={() => void save()}
        >
          {copy.r4bl_save}
        </Button>
      </fieldset>
    </section>
  );
}
