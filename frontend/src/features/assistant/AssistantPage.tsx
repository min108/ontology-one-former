import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Checkbox, Input, Popconfirm, Select } from 'antd';
import { BookOpen, MessagesSquare, Plus } from 'lucide-react';
import { Link, useSearchParams, useParams } from 'react-router-dom';
import { terms } from '../../i18n/zh-CN';
import { api } from '../../api/client';
import { useSessionStore } from '../../state/session';
import { PageHeader, PageLayout } from '../../ui';
import {
  assistantHref,
  busyRun,
  nextRunCheck,
  labels,
  read,
  write,
  type Assistant,
  type Chat,
  type Detail,
  type Directory,
} from './model';
import { argumentsFor, ToolForm } from './ToolForm';
import { Answer } from '../analysis/Answer';
import { analysisHref } from '../analysis/AnalysisPage';
import { RunCard } from './RunCard';
import { watchRun } from './sse';
import styles from './Workspace.module.css';
const c = terms.labels;
export function AssistantPage({ assistant, dock = false }: { assistant: Assistant; dock?: boolean }) {
  const { session } = useSessionStore();
  const { id: scene } = useParams();
  return (
    <Conversation
      key={[session?.workspace.tenant_id, session?.user.id, assistant, scene].join('/')}
      assistant={assistant}
      dock={dock}
      scope={session?.workspace.tenant_id + '-' + session?.user.id}
    />
  );
}
function Conversation({ assistant, dock, scope }: { assistant: Assistant; dock: boolean; scope: string }) {
  const [params, setParams] = useSearchParams(),
    client = useQueryClient();
  const [local, setLocal] = useState(''),
    [fresh, setFresh] = useState(false),
    [text, setText] = useState(params.get('q') || ''),
    [deep, setDeep] = useState(false);
  const [picked, setPicked] = useState(''),
    [values, setValues] = useState<Record<string, string>>({}),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const token = useRef(''),
    mounted = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    mounted.current = controller;
    return () => controller.abort();
  }, []);
  const { id: routeScene } = useParams();
  const scene = routeScene || params.get('scenario_id') || '';
  const directory = useQuery({
    queryKey: ['agent-workspace', scope, assistant, scene],
    queryFn: ({ signal }) =>
      read<Directory>(
        'workspaces/' + assistant + (scene ? '?scenario_id=' + encodeURIComponent(scene) : ''),
        signal,
      ),
    retry: false,
  });
  const chosen =
    (dock ? local : params.get('conversation')) ||
    (!fresh ? directory.data?.items.find((i) => i.status === 'active')?.id || '' : '');
  const queryKey = ['agent-conversation', scope, assistant, chosen];
  const detail = useQuery({
    queryKey,
    enabled: Boolean(chosen),
    queryFn: ({ signal }) => read<Detail>('conversations/' + encodeURIComponent(chosen), signal),
    retry: false,
    refetchInterval: (q) => nextRunCheck(q.state.data?.runs || []),
  });
  const current = detail.data?.assistant === assistant ? detail.data : undefined;
  const live = current?.runs.find((r) => busyRun(r.status));
  const active = live && live.status !== 'waiting_user' ? live.id : '';
  useEffect(() => {
    if (!active || !chosen) return;
    const controller = new AbortController();
    void watchRun(active, controller.signal, () => {
      if (!controller.signal.aborted)
        void client.invalidateQueries({ queryKey: ['agent-conversation', scope, assistant, chosen] });
    });
    return () => controller.abort();
  }, [active, chosen, client, scope, assistant]);
  const title = assistant === 'builder' ? c.r7_builder : c.r7_analyst;
  const tools = directory.data?.tools || [],
    tool = tools.find((t) => t.id === picked);
  const sceneState = directory.data?.scene;
  const draftAsk = Boolean(sceneState && picked === 'scenario.ask_draft');
  const sendAsk = Boolean(sceneState && picked === 'scenario.ask_send');
  const assignee = sceneState?.consultation_members.find((m) => m.id === values.assignee_id);
  const askQuestion = draftAsk ? c.r8_question : c.r7_question;
  const entity = params.get('entity_id') || '';
  function select(id: string) {
    setFresh(!id);
    token.current = '';
    if (dock) {
      setLocal(id);
      return;
    }
    const next = new URLSearchParams(params);
    if (id) next.set('conversation', id);
    else next.delete('conversation');
    setParams(next, { replace: true });
  }
  async function act(fn: (signal: AbortSignal) => Promise<void>) {
    const signal = mounted.current?.signal;
    if (busy || !signal || signal.aborted) return;
    setBusy(true);
    setError('');
    try {
      await fn(signal);
      if (signal.aborted) return;
      await client.invalidateQueries({ queryKey: ['agent-workspace', scope, assistant] });
    } catch (e) {
      if (!signal.aborted) setError(e instanceof Error ? e.message : c.r7_failed);
    } finally {
      if (!signal.aborted) {
        await client.invalidateQueries({ queryKey: ['agent-conversation', scope, assistant] });
        setBusy(false);
      }
    }
  }
  async function attach(file: File) {
    await act(async (signal) => {
      let id = chosen;
      if (!id) {
        const chat = await write<Chat>(
          'conversations',
          {
            assistant,
            title: file.name.slice(0, 36),
            context: { ...(entity ? { entity_id: entity } : {}), ...(scene ? { scenario_id: scene } : {}) },
          },
          signal,
        );
        id = chat.id;
        select(id);
      }
      const data = new FormData();
      data.append('file', file);
      await api('/v2/agent/conversations/' + encodeURIComponent(id) + '/attachments', {
        method: 'POST',
        body: data,
        signal,
      });
    });
  }
  function send() {
    void act(async (signal) => {
      if (sendAsk) return;
      if (draftAsk && (!assignee || !text.trim() || !values.why?.trim())) throw Error(c.r7_check_fields);
      const args =
        draftAsk && sceneState && assignee
          ? {
              scenario_id: sceneState.scenario_id,
              version: sceneState.version,
              assignee_id: assignee.id,
              items: [{ question: text.trim(), why: values.why.trim() }],
            }
          : argumentsFor(tool, values);
      const message = text.trim() || tool?.title || '';
      if (!message) throw Error(c.r7_enter);
      let id = chosen;
      if (!id) {
        const result = await write<Chat>(
          'conversations',
          {
            assistant,
            title: message.slice(0, 36),
            context: { ...(entity ? { entity_id: entity } : {}), ...(scene ? { scenario_id: scene } : {}) },
          },
          signal,
        );
        id = result.id;
        select(id);
      }
      token.current ||= crypto.randomUUID();
      await write(
        'turns',
        {
          conversation_id: id,
          text: message,
          profile: deep ? 'deep' : 'fast',
          client_token: token.current,
          ...(tool ? { request: { capability: tool.id, arguments: args } } : {}),
        },
        signal,
      );
      token.current = '';
      setText('');
      setPicked('');
      setValues({});
    });
  }
  function decide(id: string, choice: string) {
    void act(async (signal) => {
      await write('decisions', { conversation_id: chosen, action_id: id, choice }, signal);
    });
  }
  function renew(id: string) {
    void act(async (signal) => {
      await write('renew', { conversation_id: chosen, action_id: id }, signal);
    });
  }
  const newChat = () => {
    select('');
    setText('');
    setPicked('');
    setValues({});
    setError('');
  };
  const panel = (
    <div className={dock ? styles.dock : styles.grid}>
      {!dock && (
        <aside className={styles.history}>
          <div className={styles.row}>
            <h2>{c.r7_history}</h2>
            <Button icon={<Plus size={16} />} aria-label={c.r7_new} onClick={newChat} />
          </div>
          {directory.data?.items.map((item) => (
            <button
              key={item.id}
              className={styles.thread}
              aria-current={chosen === item.id ? 'page' : undefined}
              onClick={() => select(item.id)}
            >
              <b>{item.title}</b>
              <small>
                {labels[item.status]} · {new Date(item.updated_at).toLocaleDateString()}
              </small>
            </button>
          ))}
        </aside>
      )}
      <div className={styles.main}>
        {(error || directory.error || detail.error) && (
          <Alert type="error" showIcon title={error || directory.error?.message || detail.error?.message} />
        )}
        <header className={styles.row}>
          <h2>{current?.title || (dock ? title : c.r7_empty_chat)}</h2>
          {dock ? (
            <Link
              to={{
                pathname: scene
                  ? '/build/scenarios/' + encodeURIComponent(scene) + '/assistant'
                  : assistantHref(assistant),
                search: chosen ? '?conversation=' + encodeURIComponent(chosen) : '',
              }}
            >
              {c.r7_fullscreen}
            </Link>
          ) : (
            current?.status === 'active' &&
            !live && (
              <Button
                size="small"
                disabled={busy}
                onClick={() =>
                  void act(async (signal) => {
                    await write('conversations/' + encodeURIComponent(chosen) + '/archive', {}, signal);
                  })
                }
              >
                {c.r7_archive}
              </Button>
            )
          )}
        </header>
        {assistant === 'analyst' && !dock && (
          <Link to={assistantHref(assistant) + '?workflow=source_report'}>{c.r7_source_report}</Link>
        )}
        {current && !dock && (
          <details>
            <summary>{c.r7_manage}</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const name = String(new FormData(e.currentTarget).get('title') || '').trim();
                if (name)
                  void act(async (signal) => {
                    await api('/v2/agent/conversations/' + encodeURIComponent(chosen), {
                      method: 'PATCH',
                      body: JSON.stringify({ title: name }),
                      signal,
                    });
                  });
              }}
            >
              <label>
                {c.r7_chat_title}
                <Input key={chosen} name="title" required maxLength={100} defaultValue={current.title} />
              </label>
              <Button htmlType="submit" disabled={busy}>
                {c.r7_rename}
              </Button>
            </form>
            {current.status === 'archived' && (
              <Popconfirm
                title={c.r7_erase_confirm}
                okText={c.r7_erase}
                onConfirm={() =>
                  void act(async (signal) => {
                    await write(
                      'conversations/' + encodeURIComponent(chosen) + '/erase',
                      { confirm: true },
                      signal,
                    );
                    select('');
                  })
                }
              >
                <Button danger>{c.r7_erase}</Button>
              </Popconfirm>
            )}
          </details>
        )}
        {!current?.messages.length && (
          <div className={styles.intro}>
            {assistant === 'builder' ? <MessagesSquare aria-hidden /> : <BookOpen aria-hidden />}
            <p>{assistant === 'builder' ? c.r7_builder_intro : c.r7_analyst_intro}</p>
          </div>
        )}
        {(current?.context.entity_id || entity) && (
          <p>
            {c.r7_context} ·{' '}
            <Link to={'/ontology/elements/' + encodeURIComponent(current?.context.entity_id || entity)}>
              {current?.context.entity_id || entity}
            </Link>
          </p>
        )}
        {Boolean(current?.attachments?.length) && (
          <ul>
            {current?.attachments.map((a) => (
              <li key={a.id}>
                {a.filename} · {Math.ceil(a.size_bytes / 1024)} KB{' '}
                {assistant === 'analyst' && /\.(csv|xlsx)$/i.test(a.filename) && (
                  <Link to={analysisHref(chosen, 'attachment', a.id)}>{c.r9_open_table}</Link>
                )}
                {a.material_id ? (
                  <Link to={'/ontology/elements/' + encodeURIComponent(a.material_id)}>
                    {c.r7_open_result}
                  </Link>
                ) : (
                  assistant === 'builder' &&
                  tools.some((t) => t.id === 'attachment.promote') && (
                    <Button
                      size="small"
                      onClick={() => {
                        setPicked('attachment.promote');
                        setValues({ conversation_id: chosen, attachment_id: a.id });
                        setText(c.r7_promote);
                      }}
                    >
                      {c.r7_promote}
                    </Button>
                  )
                )}
              </li>
            ))}
          </ul>
        )}
        {current?.messages.map((m) => (
          <div key={m.id} className={styles.message}>
            <small>{m.role === 'user' ? c.r7_me : title}</small>
            <p>{m.text}</p>
            {m.role === 'user' &&
              current.runs
                .filter((r) => r.id === m.run_id)
                .map((run) => (
                  <div key={run.id}>
                    <RunCard
                      run={run}
                      busy={busy}
                      tools={tools}
                      scene={sceneState}
                      decide={decide}
                      renew={renew}
                    />
                    {assistant === 'analyst' && <Answer run={run} cid={chosen} />}
                  </div>
                ))}
          </div>
        ))}
        {current?.status !== 'archived' && (
          <form
            className={styles.compose}
            onSubmit={(e) => {
              e.preventDefault();
              send();
            }}
          >
            <label className={styles.field}>
              {askQuestion}
              <Input.TextArea
                rows={dock ? 2 : 3}
                maxLength={draftAsk ? 500 : 6000}
                aria-label={askQuestion}
                value={text}
                onChange={(e) => {
                  token.current = '';
                  setText(e.target.value);
                }}
                placeholder={assistant === 'builder' ? c.r7_builder_example : c.r7_analyst_example}
              />
            </label>
            <label className={styles.field}>
              {c.r7_operation}
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                value={picked || undefined}
                placeholder={c.r7_auto}
                aria-label={c.r7_operation}
                options={tools.map((t) => ({ value: t.id, label: t.title }))}
                onChange={(v) => {
                  setPicked(v || '');
                  setValues(
                    v === 'semantic.search'
                      ? { q: text }
                      : entity
                        ? v === 'recipe.start'
                          ? { material_id: entity }
                          : { entity_id: entity }
                        : {},
                  );
                  token.current = '';
                }}
              />
            </label>
            {draftAsk && sceneState ? (
              <div className={styles.fields}>
                <label className={styles.field}>
                  {c.r8_ask_who}
                  <Select
                    aria-label={c.r8_ask_who}
                    showSearch
                    optionFilterProp="label"
                    value={assignee?.id}
                    options={sceneState.consultation_members.map((m) => ({ value: m.id, label: m.label }))}
                    onChange={(v) => {
                      token.current = '';
                      setValues({ ...values, assignee_id: v });
                    }}
                  />
                </label>
                <label className={styles.field}>
                  {c.r8_why}
                  <Input
                    aria-label={c.r8_why}
                    maxLength={500}
                    value={values.why || ''}
                    onChange={(e) => {
                      token.current = '';
                      setValues({ ...values, why: e.target.value });
                    }}
                  />
                </label>
              </div>
            ) : sendAsk ? (
              <Link to={'/build/scenarios/' + encodeURIComponent(scene) + '/guide#consultations'}>
                {c.r8_asks}
              </Link>
            ) : (
              tool && (
                <ToolForm
                  tool={tool}
                  values={values}
                  change={(v) => {
                    setValues(v);
                    token.current = '';
                  }}
                />
              )
            )}
            <div className={styles.row}>
              <label>
                {c.r7_attach}
                <input
                  type="file"
                  accept=".txt,.md,.csv,.xlsx,.docx,.pdf"
                  aria-label={c.r7_attach}
                  disabled={busy || Boolean(live)}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (file) void attach(file);
                  }}
                />
              </label>
              <Checkbox checked={deep} onChange={(e) => setDeep(e.target.checked)}>
                {c.r7_deep}
              </Checkbox>
              {live ? (
                <Button
                  onClick={() =>
                    void act(async (signal) => {
                      await write('cancel', { conversation_id: chosen, run_id: live.id }, signal);
                    })
                  }
                >
                  {c.r7_stop}
                </Button>
              ) : (
                <Button
                  type="primary"
                  htmlType="submit"
                  aria-label={c.r7_send}
                  loading={busy}
                  disabled={
                    directory.isLoading ||
                    sendAsk ||
                    (draftAsk && (!assignee || !text.trim() || !values.why?.trim())) ||
                    (!text.trim() && !tool)
                  }
                >
                  {c.r7_send}
                </Button>
              )}
            </div>
          </form>
        )}
      </div>
    </div>
  );
  return dock ? (
    panel
  ) : (
    <PageLayout variant="workbench" header={<PageHeader title={title} />}>
      {panel}
    </PageLayout>
  );
}
