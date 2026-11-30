import { Alert, Button, Modal } from 'antd';
import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import { terms } from '../../i18n/zh-CN';
import { beginWorkspaceUpload } from '../../state/workspace-guard';
import { useBuildIdentity, useLifetime } from '../build/shared';
import styles from '../build/Build.module.css';

const c = terms.labels;
type Imported = { total: number; created: number; updated: number; material_id: string };
export function AssetImportControl({
  kind,
  onImported,
}: {
  kind: 'data' | 'rule' | 'skill';
  onImported: () => void;
}) {
  const identity = useBuildIdentity();
  const lifetime = useLifetime();
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<Imported>();
  const [error, setError] = useState('');
  const template = '/api/asset-import/template/' + kind;
  function choose() {
    if (file.current) {
      file.current.value = '';
      file.current.click();
    }
  }
  async function upload(input?: File) {
    const signal = lifetime.current?.signal;
    if (!input || !identity.canEdit || signal?.aborted || busy) return;
    setOpen(true);
    setResult(undefined);
    const problem = !/\.xlsx$/i.test(input.name)
      ? c.r12_asset_type_error
      : input.size > 30 * 1024 * 1024
        ? c.r12_asset_size_error
        : '';
    setError(problem);
    if (problem) return;
    const finish = beginWorkspaceUpload();
    setBusy(true);
    try {
      const form = new FormData();
      form.append('file', input);
      const saved = await api<Imported>('/asset-import/' + kind, { method: 'POST', body: form, signal });
      if (!signal?.aborted) {
        setResult(saved);
        onImported();
      }
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      finish();
      if (!signal?.aborted) setBusy(false);
    }
  }
  return (
    <>
      <a href={template} download>
        {c.r12_asset_template}
      </a>
      {identity.canEdit && (
        <>
          <Button onClick={choose} loading={busy}>
            {c.r12_asset_import}
          </Button>
          <input
            ref={file}
            type="file"
            aria-label={
              {
                data: c.r12_asset_choose_data,
                rule: c.r12_asset_choose_rule,
                skill: c.r12_asset_choose_skill,
              }[kind]
            }
            accept=".xlsx"
            hidden
            onChange={(e) => void upload(e.target.files?.[0])}
          />
          <Modal
            open={open}
            title={c.r12_asset_import}
            onCancel={() => !busy && setOpen(false)}
            closable={!busy}
            mask={{ closable: !busy }}
            footer={
              <div className={styles.actions}>
                <a href={template} download>
                  {c.r12_asset_empty_template}
                </a>
                <Button disabled={busy} onClick={choose}>
                  {c.r12_asset_reselect}
                </Button>
                <Button disabled={busy} onClick={() => setOpen(false)}>
                  {c.r4bl_confirm}
                </Button>
              </div>
            }
          >
            {busy && <p role="status">{terms.states.loading.title}</p>}
            {error && <Alert type="error" role="alert" title={error} />}
            {result && (
              <div className={styles.stack}>
                <h3>{c.r12_asset_imported}</h3>
                <dl>
                  {[
                    [c.r12_asset_read, result.total],
                    [c.r12_asset_added, result.created],
                    [c.r12_asset_updated, result.updated],
                  ].map(([k, v]) => (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
                </dl>
                <Link to={'/materials/' + encodeURIComponent(result.material_id)}>
                  {c.r12_asset_original_import}
                </Link>
              </div>
            )}
          </Modal>
        </>
      )}
    </>
  );
}
