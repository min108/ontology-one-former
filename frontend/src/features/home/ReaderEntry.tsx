import { Alert, Button, Input, Modal } from 'antd';
import { useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { invokeCapability } from '../../api/client';
import { terms } from '../../i18n/zh-CN';
import { useSessionStore } from '../../state/session';
import { UploadPanel } from '../build/sources/SourceDesk';
import { useLifetime } from '../build/shared';
import styles from './Home.module.css';

const words = terms.readerIntake,
  copy = terms.labels;

function intent(text: string) {
  const q = text.trim().replace(/\s+/g, '');
  if (/^(?:请问|查找|查询|搜索|检索|查一下|找一下|哪些|如何|怎样|怎么|有没有)|[？?]$/.test(q))
    return 'search';
  const clauses = q.split(/[，,。！!]/);
  const submission = /^(?:我(?:们)?(?:想|要|希望)?|请)?(?:上传|提交|交给|交一份|交份|交材料)/;
  if (
    clauses.some(
      (line) =>
        (/材料|文件|制度|文档/.test(line) && submission.test(line)) ||
        /^我(?:们)?有.{0,6}(?:材料|制度|文件|文档).*(?:用上|整理|提交)/.test(line),
    )
  )
    return 'material';
  const proposal = /^(?:我(?:们)?(?:想|要|希望)?|请)?(?:新建|发起|建立|建)(?:一个|个)?(?:业务)?场景/;
  const goal =
    /^(?:我(?:们)?)?(?:想|希望|打算)(?:让|请)?(?:AI|平台|助手)?(?:帮(?:我们|我)?忙?)?(?:盯住|盯着|跟踪|解决)/i;
  if (
    clauses.some(
      (line) =>
        proposal.test(line) ||
        goal.test(line) ||
        /^(?:我(?:们)?)?(?:想|希望)?(?:围绕.+建起来|把.+管起来)/.test(line),
    )
  )
    return 'scene';
  return 'search';
}

function sceneName(sentence: string) {
  const topic = sentence
    .replace(
      /^\s*(?:我(?:们)?\s*)?(?:(?:想|希望|打算)\s*)?(?:让\s*(?:AI|平台|助手)\s*)?(?:帮(?:我们|我)?忙?\s*)?(?:盯住|盯着|跟踪)?\s*/i,
      '',
    )
    .replace(/[。！？?!]+$/, '')
    .trim();
  return Array.from(topic || sentence)
    .slice(0, 12)
    .join('');
}

export function ReaderEntry({ atHome }: { atHome: boolean }) {
  const session = useSessionStore((s) => s.session);
  const permissions = useSessionStore((s) => s.permission_keys);
  const contributor = atHome && !!session && !session.workspace.readonly && session.user.role === 'analyst';
  const canSubmit = contributor && permissions.includes('source.submit');
  const canPropose = contributor && permissions.includes('scenario.propose');
  const navigate = useNavigate(),
    [params, setParams] = useSearchParams();
  const [text, setText] = useState(''),
    [proposition, setProposition] = useState(''),
    [sceneOpen, setSceneOpen] = useState(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const request = useRef<{ sentence: string; key: string } | undefined>(undefined);
  const life = useLifetime();
  const materialOpen = canSubmit && params.get('upload') === '1';
  function material(open: boolean) {
    setSceneOpen(false);
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (open) next.set('upload', '1');
        else {
          next.delete('upload');
          next.delete('intake');
        }
        return next;
      },
      { replace: true },
    );
  }
  function scene(q: string) {
    setError('');
    setProposition(q);
    setSceneOpen(true);
  }
  function search(q: string) {
    const target = intent(q);
    if (canPropose && target === 'scene') scene(q);
    else if (canSubmit && target === 'material') material(true);
    else navigate('/ontology/catalog?' + new URLSearchParams({ q }));
  }
  async function start() {
    const sentence = proposition.trim();
    if (!canPropose || !sentence || busy) return;
    if (sentence.length > 500) {
      setError(words.sceneLimit);
      return;
    }
    const signal = life.current?.signal;
    setBusy(true);
    setError('');
    try {
      if (request.current?.sentence !== sentence) request.current = { sentence, key: crypto.randomUUID() };
      const res = await invokeCapability<{ data: { scenario_id: string } }>(
        'scenario.propose',
        {
          title: sceneName(sentence),
          proposition: sentence,
        },
        { signal, idempotencyKey: request.current.key },
      );
      if (!signal?.aborted)
        await navigate('/build/scenarios/' + encodeURIComponent(res.data.scenario_id) + '/guide');
    } catch (reason) {
      if (!signal?.aborted) setError(reason instanceof Error ? reason.message : copy.r2_failure);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <section className={styles.card}>
      <h2>{canSubmit || canPropose ? words.entry : copy.r4bl_ask_search}</h2>
      <Input.Search
        aria-label={copy.r2_catalog_search}
        placeholder={canSubmit || canPropose ? words.searchHint : undefined}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onSearch={(q, event) => {
          event?.preventDefault();
          search(q);
        }}
      />
      <div className={styles.actions}>
        <Link to={'/apply/assistant?' + new URLSearchParams({ q: text })}>{terms.actions.r2_ask}</Link>
        {canSubmit && <Button onClick={() => material(true)}>{words.submit}</Button>}
        {canPropose && <Button onClick={() => scene(text)}>{copy.r6_scene_start}</Button>}
      </div>
      {materialOpen && (
        <Modal open title={words.submit} footer={null} onCancel={() => material(false)}>
          <UploadPanel ledger={false} contribution onComplete={() => material(false)} />
        </Modal>
      )}
      {canPropose && sceneOpen && (
        <Modal open title={copy.r6_scene_start} footer={null} onCancel={() => !busy && setSceneOpen(false)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void start();
            }}
          >
            <label>
              {words.sceneHint}
              <Input.TextArea
                rows={3}
                maxLength={500}
                value={proposition}
                onChange={(e) => setProposition(e.target.value)}
              />
            </label>
            {error && <Alert role="alert" type="error" title={error} />}
            <div className={styles.actions}>
              <Button type="primary" htmlType="submit" disabled={!proposition.trim()} loading={busy}>
                {words.startGuide}
              </Button>
              {canSubmit && (
                <Button disabled={busy} onClick={() => material(true)}>
                  {words.asMaterial}
                </Button>
              )}
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}
