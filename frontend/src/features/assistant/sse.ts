import { workspaceHeaders } from '@legacy/api';

export async function watchRun(run: string, signal: AbortSignal, notify: () => void) {
  let seq = 0;
  const stop = () =>
    new Promise<void>((resolve) => {
      if (signal.aborted) return resolve();
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener('abort', finish);
        resolve();
      };
      const timer = setTimeout(finish, 1200);
      signal.addEventListener('abort', finish, { once: true });
    });
  while (!signal.aborted) {
    try {
      const headers = new Headers({ Accept: 'text/event-stream', 'Last-Event-ID': String(seq) });
      for (const [name, value] of Object.entries(workspaceHeaders())) if (value) headers.set(name, value);
      const r = await fetch('/api/v2/agent/runs/' + encodeURIComponent(run) + '/events', {
        headers,
        credentials: 'include',
        signal,
        cache: 'no-store',
      });
      if (!r.ok || !r.body) {
        notify();
        if ([401, 403, 404].includes(r.status)) return;
        await stop();
        continue;
      }
      const reader = r.body.getReader(),
        decoder = new TextDecoder();
      let buffer = '';
      try {
        while (!signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true }).replace(/\r/g, '');
          let pos = buffer.indexOf('\n\n');
          while (pos >= 0) {
            const frame = buffer.slice(0, pos);
            buffer = buffer.slice(pos + 2);
            if (frame.startsWith('event: reset')) {
              notify();
              return;
            }
            const line = /^id: (\d+)$/m.exec(frame);
            if (line && Number(line[1]) > seq) {
              seq = Number(line[1]);
              notify();
            }
            pos = buffer.indexOf('\n\n');
          }
        }
      } finally {
        reader.releaseLock();
      }
      if (!signal.aborted) notify();
    } catch {
      if (signal.aborted) return;
    }
    await stop();
  }
}
