import { Alert } from 'antd';
import { useRef, useState } from 'react';
import { terms } from '../../../i18n/zh-CN';
import { useLifetime } from '../shared';
import { invoke } from '../../ontology/objects/model';

export const c = terms.labels;
export function useWorkAction() {
  const life = useLifetime(),
    active = useRef(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  async function run<T>(name: string, args: unknown, onDone: (data: T) => void | Promise<void>) {
    if (active.current) return;
    const signal = life.current?.signal;
    active.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await invoke<T>(name, args, signal);
      if (!signal?.aborted) await onDone(result);
    } catch (e) {
      if (!signal?.aborted) setError(e instanceof Error ? e.message : c.r2_failure);
    } finally {
      active.current = false;
      if (!signal?.aborted) setBusy(false);
    }
  }
  return { run, busy, error, feedback: error ? <Alert type="error" role="alert" title={error} /> : null };
}
