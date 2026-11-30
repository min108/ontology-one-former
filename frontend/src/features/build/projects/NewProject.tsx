import { Input, Modal, Select } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useWorkspaceDialogGuard } from '../../../app/useWorkspaceGuard';
import { BusinessDatePicker } from '../../../ui';
import { terms } from '../../../i18n/zh-CN';
import { useWorkAction } from '../workbenches/shared';
import styles from '../Build.module.css';
import { c } from './model';

export default function NewProject({ initialMode, close }: { initialMode: string; close: () => void }) {
  const [form, setForm] = useState({
    mode: initialMode === 'special_review' ? initialMode : 'co_build',
    title: '',
    owner: '',
    objective: '',
    scope: '',
    domain: c.defaultDomain,
    due: '',
    outputs: '',
    workType: c.types.delivery,
    period: '',
  });
  const field = (key: keyof typeof form, value: string) => setForm((f) => ({ ...f, [key]: value }));
  const action = useWorkAction(),
    nav = useNavigate();
  useWorkspaceDialogGuard('new-work-project', form);
  const special = form.mode === 'special_review';
  const ready = !!(form.title.trim() && form.objective.trim() && form.scope.trim());
  async function save() {
    if (!ready) return;
    const common = {
      title: form.title.trim(),
      objective: form.objective.trim(),
      scope: form.scope.trim(),
      owner: form.owner.trim(),
    };
    if (special) {
      await action.run<{ id: string }>(
        'special.save',
        {
          ...common,
          work_type: form.workType,
          work_period: form.period.trim(),
          original_work_status: c.originalDone,
        },
        async ({ id }) => {
          close();
          await nav('/build/specials/' + encodeURIComponent(id) + '?panel=materials');
        },
      );
    } else {
      await action.run<{ entity: { id: string } }>(
        'element.create_draft',
        {
          kind: 'project',
          title: common.title,
          summary: common.objective,
          domain: form.domain.trim() || c.defaultDomain,
          payload: {
            ...common,
            project_mode: 'co_build',
            due_date: form.due,
            expected_outputs: form.outputs
              .split(/[；;\n]/)
              .map((v) => v.trim())
              .filter(Boolean),
            progress: 0,
          },
        },
        async ({ entity }) => {
          close();
          await nav('/projects/' + encodeURIComponent(entity.id));
        },
      );
    }
  }
  return (
    <Modal
      open
      title={c.create}
      okText={special ? c.createSpecial : c.createCo}
      cancelText={terms.actions.cancel}
      okButtonProps={{ disabled: !ready }}
      confirmLoading={action.busy}
      onOk={() => void save()}
      onCancel={() => {
        if (!action.busy) close();
      }}
    >
      <div className={styles.stack}>
        <label>
          {c.mode}
          <Select
            aria-label={c.mode}
            value={form.mode}
            onChange={(v) => field('mode', v)}
            options={[
              { value: 'co_build', label: c.co },
              { value: 'special_review', label: c.special },
            ]}
          />
        </label>
        <label>
          {c.name}
          <Input value={form.title} maxLength={200} onChange={(e) => field('title', e.target.value)} />
        </label>
        {special ? (
          <label>
            {c.workType}
            <Select
              aria-label={c.workType}
              value={form.workType}
              options={Object.values(c.types).map((v) => ({ value: v, label: v }))}
              onChange={(v) => field('workType', v)}
            />
          </label>
        ) : (
          <label>
            {c.domain}
            <Input value={form.domain} onChange={(e) => field('domain', e.target.value)} />
          </label>
        )}
        <label>
          {c.organizer}
          <Input value={form.owner} onChange={(e) => field('owner', e.target.value)} />
        </label>
        <label>
          {c.objective}
          <Input.TextArea
            rows={2}
            value={form.objective}
            onChange={(e) => field('objective', e.target.value)}
          />
        </label>
        <label>
          {c.scope}
          <Input.TextArea rows={3} value={form.scope} onChange={(e) => field('scope', e.target.value)} />
        </label>
        {special ? (
          <label>
            {c.period}
            <Input value={form.period} onChange={(e) => field('period', e.target.value)} />
          </label>
        ) : (
          <>
            <label>
              {c.due}
              <BusinessDatePicker
                aria-label={c.due}
                value={form.due}
                onChange={(value) => field('due', value)}
              />
            </label>
            <label>
              {c.outputs}
              <Input.TextArea
                rows={2}
                value={form.outputs}
                onChange={(e) => field('outputs', e.target.value)}
              />
            </label>
          </>
        )}
        {action.feedback}
      </div>
    </Modal>
  );
}
