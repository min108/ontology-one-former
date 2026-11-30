import { Button, Input, Radio } from 'antd';
import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { PageHeader, PageLayout } from '../../../ui';
import { ResourceState } from '../../admin/shared';
import { useRead } from '../../ontology/objects/model';
import { useBuildIdentity } from '../shared';
import { c, useWorkAction } from './shared';
import s from '../Build.module.css';

type Transcript = {
  id: string;
  title: string;
  version: number;
  mode: string;
  turns: { id: string; content: string; locator: string }[];
  question?: string;
  changeset_id?: string;
};
export default function InterviewPage() {
  const [params] = useSearchParams();
  const { key } = useBuildIdentity();
  const id = params.get('session') || params.get('record') || params.get('id') || '';
  return <Desk key={key + id} id={id} />;
}
function Desk({ id }: { id: string }) {
  const nav = useNavigate(),
    op = useWorkAction();
  const list = useRead<{ items: Transcript[] }>('interview.list', {}, !id);
  const current = useRead<Transcript>('interview.get', { material_id: id }, Boolean(id));
  const [title, setTitle] = useState(''),
    [text, setText] = useState(''),
    [mode, setMode] = useState('interview');
  const record = current.data;
  const link = (sid: string) => '/build/sources?tab=interviews&session=' + encodeURIComponent(sid);
  function save() {
    void op.run<Transcript>(
      'interview.record',
      id ? { material_id: id, version: record?.version, text } : { title, text, mode },
      async (v) => {
        setText('');
        if (!id) await nav(link(v.id));
        else await current.refetch();
      },
    );
  }
  const changeset = (cs: string) => '/build/changesets/' + encodeURIComponent(cs);
  return (
    <PageLayout
      variant="archive"
      header={
        <PageHeader
          title={record?.title || c.r8_interview}
          back={{ href: '/build/sources', label: c.r6_source_center }}
          extra={<Link to="/experience">{c.r8_interview_advanced}</Link>}
        />
      }
    >
      {op.feedback}
      {id && (!record || current.error) ? (
        <ResourceState error={current.error?.message} reload={() => void current.refetch()} />
      ) : (
        <>
          <section className={s.card}>
            <h2>{record ? c.r8_original : c.r8_new_interview}</h2>
            <div className={s.stack}>
              {!id && (
                <>
                  <label>
                    {c.r8_topic}
                    <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={160} />
                  </label>
                  <Radio.Group
                    aria-label={c.r8_entry}
                    value={mode}
                    onChange={(e) => setMode(e.target.value)}
                    options={[
                      { label: c.r8_live, value: 'interview' },
                      { label: c.r8_record, value: 'record' },
                    ]}
                  />
                </>
              )}
              {record?.turns.map((t) => (
                <blockquote key={t.id}>
                  <p>{t.content}</p>
                  <small>{t.locator}</small>
                </blockquote>
              ))}
              <label>
                {record?.question || c.r8_narrative}
                <Input.TextArea
                  rows={4}
                  maxLength={4000}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                />
              </label>
              <div className={s.actions}>
                <Button
                  type="primary"
                  loading={op.busy}
                  disabled={!text.trim() || (!id && !title.trim())}
                  onClick={save}
                >
                  {c.r8_save_original}
                </Button>
                {record && (
                  <Button
                    disabled={op.busy}
                    onClick={() =>
                      void op.run<{ changeset_id: string }>(
                        'interview.finish',
                        { material_id: id, version: record.version },
                        (v) => nav(changeset(v.changeset_id)),
                      )
                    }
                  >
                    {c.r8_form_knowledge}
                  </Button>
                )}
                {record?.changeset_id && (
                  <Link to={changeset(record.changeset_id)}>{c.r8_open_proposal}</Link>
                )}
              </div>
            </div>
          </section>
          {!id && (
            <section className={s.card}>
              <h2>{c.r8_previous_interviews}</h2>
              {list.error || !list.data ? (
                <ResourceState error={list.error?.message} reload={() => void list.refetch()} />
              ) : list.data.items.length ? (
                <ul>
                  {list.data.items.map((i) => (
                    <li key={i.id}>
                      <Link to={link(i.id)}>{i.title}</Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>{c.r8_no_interviews}</p>
              )}
            </section>
          )}
        </>
      )}
    </PageLayout>
  );
}
