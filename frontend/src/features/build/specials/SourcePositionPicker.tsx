import { Button, Space } from 'antd';
import { useRef, useState } from 'react';
import type { SourcePosition } from '../../../api/generated/types';
import { ResourceState, useResource } from '../../admin/shared';
import { c, Field, PageNav, Pick, type Material } from './shared';
import styles from '../Build.module.css';

type Source = {
  source_version?: string;
  source_text?: string;
  chunks?: { id: string; heading: string; locator: string; content: string; source_start?: number }[];
  rows?: { row_no: number; values: Record<string, string> }[];
  total?: number;
};

export default function SourcePositionPicker({
  project,
  material,
  value,
  onChange,
}: {
  project: string;
  material: Material;
  value?: SourcePosition;
  onChange: (ref?: SourcePosition) => void;
}) {
  const [offset, setOffset] = useState(0),
    [match, setMatch] = useState(-1);
  const passage = useRef<HTMLTextAreaElement>(null);
  const [chunk, setChunk] = useState(''),
    [rowNo, setRowNo] = useState('');
  const source = useResource<Source>(
    '/special-projects/' +
      encodeURIComponent(project) +
      '/source/' +
      encodeURIComponent(material.id) +
      '?offset=' +
      offset,
  );
  if (!source.data || source.error) return <ResourceState error={source.error} reload={source.reload} />;
  const data = source.data;
  const current = data.chunks?.find((x) => x.id === chunk);
  const text = current?.content ?? data.source_text ?? '';
  function changeQuote(quote: string, start?: number, end?: number) {
    onChange({
      source_id: material.id,
      source_version: data.source_version,
      chunk_id: chunk || undefined,
      quote,
      start,
      end,
    });
  }
  function capture(start: number, end: number) {
    if (end <= start) return;
    const base = current?.source_start ?? 0;
    setMatch(start);
    // DOM positions are UTF-16 offsets. Source anchors count Unicode code points.
    changeQuote(
      text.slice(start, end),
      base + Array.from(text.slice(0, start)).length,
      base + Array.from(text.slice(0, end)).length,
    );
  }
  function captureSelection() {
    const box = passage.current;
    if (box) capture(box.selectionStart, box.selectionEnd);
  }
  const quote = value?.quote ?? '';
  const nextMatch = quote.trim().length >= 4 ? text.indexOf(quote, match + 1) : -1;
  const previousMatch = quote.trim().length >= 4 && match > 0 ? text.lastIndexOf(quote, match - 1) : -1;
  function chooseMatch(at: number) {
    if (at < 0) return;
    const end = at + quote.length;
    capture(at, end);
    passage.current?.focus();
    passage.current?.setSelectionRange(at, end);
  }
  if (material.kind === 'dataset') {
    const selected = data.rows?.find((r) => String(r.row_no) === rowNo);
    return (
      <>
        <Pick
          name={c.originalRow}
          values={rowNo ? [rowNo] : []}
          options={(data.rows ?? []).map((row) => ({
            value: String(row.row_no),
            label: [row.row_no, ...Object.values(row.values).filter(Boolean).slice(0, 2)].join(' · '),
          }))}
          onChange={([id]) => {
            setRowNo(id ?? '');
            onChange(undefined);
          }}
        />
        <PageNav
          total={data.total ?? 0}
          offset={offset}
          limit={30}
          onChange={(next) => {
            setOffset(next);
            setRowNo('');
            onChange(undefined);
          }}
        />
        {selected && (
          <Pick
            name={c.originalColumn}
            values={value?.column_name ? [value.column_name] : []}
            options={Object.keys(selected.values).map((k) => ({ value: k, label: k }))}
            onChange={([column]) =>
              onChange(
                column === undefined
                  ? undefined
                  : {
                      source_id: material.id,
                      row_no: selected.row_no,
                      column_name: column,
                      quote: selected.values[column],
                    },
              )
            }
          />
        )}
        {value?.column_name && (
          <p>
            {c.selectedValue} · {value.quote || c.emptyValue}
          </p>
        )}
      </>
    );
  }
  const options = (data.chunks ?? [])
    .filter((x) => x.id && typeof x.source_start === 'number')
    .map((x) => ({
      value: x.id,
      label: [x.heading, x.locator].filter(Boolean).join(' · ') || x.content.slice(0, 64),
    }));
  return (
    <>
      {options.length > 0 && (
        <Pick
          name={c.originalSegment}
          values={chunk ? [chunk] : []}
          options={options}
          onChange={([id]) => {
            setChunk(id ?? '');
            onChange(undefined);
          }}
        />
      )}
      <label className={styles.field}>
        {c.chooseExcerpt}
        <textarea
          aria-label={c.chooseExcerpt}
          readOnly
          rows={6}
          value={text}
          ref={passage}
          onMouseUp={captureSelection}
          onKeyUp={captureSelection}
        />
      </label>
      <p>{c.excerptHint}</p>
      <Field
        name={c.quote}
        value={quote}
        onChange={(q) => {
          setMatch(-1);
          changeQuote(q);
        }}
        multiline
      />
      <Space wrap>
        <Button onClick={captureSelection}>{c.useSelection}</Button>
        {quote.trim().length >= 4 && (
          <>
            <Button disabled={previousMatch < 0} onClick={() => chooseMatch(previousMatch)}>
              {c.previousOccurrence}
            </Button>
            <Button disabled={nextMatch < 0} onClick={() => chooseMatch(nextMatch)}>
              {c.nextOccurrence}
            </Button>
          </>
        )}
      </Space>
      {match >= 0 && value?.start != null && (
        <p aria-live="polite">
          {c.chosenPassage} · {text.slice(Math.max(0, match - 16), match)}
          <mark>{quote}</mark>
          {text.slice(match + quote.length, match + quote.length + 16)}
        </p>
      )}
    </>
  );
}
