import { Button, Input, Modal, Space } from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { terms } from '../../../i18n/zh-CN';
import { PageLayout, PageHeader } from '../../../ui';
import { useWorkspaceDialogGuard } from '../../../app/useWorkspaceGuard';
import { ResourceState } from '../../admin/shared';
import { useRead } from '../../ontology/objects/model';
import { useBuildIdentity } from '../shared';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
const c = terms.specials;
export default function SpecialDirectory() {
  const [search, setSearch] = useState(''),
    [offset, setOffset] = useState(0),
    [open, setOpen] = useState(false),
    [title, setTitle] = useState(''),
    [scope, setScope] = useState(''),
    [workType, setWorkType] = useState('');
  const nav = useNavigate(),
    identity = useBuildIdentity(),
    act = useWorkAction();
  const query = useRead<{
    items: { id: string; title: string; version: number; status: string }[];
    total: number;
  }>('special.list', { search, offset });
  useWorkspaceDialogGuard(open ? 'new-special' : '', { title, scope, workType });
  return (
    <PageLayout
      variant="list"
      header={
        <PageHeader
          title={c.title}
          primaryAction={identity.canEdit ? { label: c.new, onClick: () => setOpen(true) } : undefined}
        />
      }
    >
      <Input.Search
        aria-label={c.titleSearch}
        placeholder={c.titleSearch}
        value={search}
        onChange={(e) => {
          setSearch(e.target.value);
          setOffset(0);
        }}
        allowClear
      />
      {!query.data || query.error ? (
        <ResourceState error={query.error?.message} reload={() => void query.refetch()} />
      ) : (
        <section className={styles.card}>
          {query.data.items.length ? (
            <ul>
              {query.data.items.map((item) => (
                <li key={item.id}>
                  <Link to={'/build/specials/' + encodeURIComponent(item.id)}>{item.title}</Link>
                  {' · '}
                  {terms.statuses.element[item.status as keyof typeof terms.statuses.element] ?? item.status}
                </li>
              ))}
            </ul>
          ) : (
            <p>{c.noRecords}</p>
          )}
          {query.data.total > 30 && (
            <Space>
              <Button disabled={!offset} onClick={() => setOffset(offset - 30)}>
                {c.prev}
              </Button>
              <span>
                {offset + 1}–{Math.min(offset + 30, query.data.total)} / {query.data.total}
              </span>
              <Button disabled={offset + 30 >= query.data.total} onClick={() => setOffset(offset + 30)}>
                {c.next}
              </Button>
            </Space>
          )}
        </section>
      )}
      <Link to="/projects">{c.allScenes}</Link>
      <Modal
        open={open}
        title={c.new}
        okText={c.start}
        cancelText={terms.actions.cancel}
        confirmLoading={act.busy}
        okButtonProps={{ disabled: !title.trim() || !scope.trim() }}
        onCancel={() => {
          if (!act.busy) setOpen(false);
        }}
        onOk={() =>
          void act.run<{ id: string }>(
            'special.save',
            {
              title: title.trim(),
              scope: scope.trim(),
              ...(workType.trim() ? { work_type: workType.trim() } : {}),
            },
            async (result) => {
              setOpen(false);
              await nav('/build/specials/' + encodeURIComponent(result.id));
            },
          )
        }
      >
        <div className={styles.stack}>
          <label>
            {c.name}
            <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} />
          </label>
          <label>
            {c.workType}
            <Input value={workType} onChange={(e) => setWorkType(e.target.value)} maxLength={120} />
          </label>
          <label>
            {c.scope}
            <Input.TextArea
              value={scope}
              onChange={(e) => setScope(e.target.value)}
              maxLength={12000}
              rows={4}
            />
          </label>
          {act.feedback}
        </div>
      </Modal>
    </PageLayout>
  );
}
