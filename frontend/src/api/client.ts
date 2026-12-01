import {
  assertBusinessReady,
  csrfHeaders,
  workspaceHeaders,
  notifyUnauthorized,
  setBusinessBlocked,
  invalidateRequests,
  registerPendingUpload,
} from '@legacy/api';
import { useScopeStore } from '../state/scope';
import { terms } from '../i18n/zh-CN';
import { setWorkspaceTransition } from '../state/workspace-guard';

let epoch = 0;
const pending = new Set<AbortController>();
const aborted = () => new DOMException(terms.labels.client_request_cancelled, 'AbortError');
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public detail: unknown = null,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}
export function invalidateClientRequests(): void {
  epoch++;
  for (const controller of pending) controller.abort();
  pending.clear();
}
function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}
function apiPath(path: string): string {
  if (
    !path.startsWith('/') ||
    path.startsWith('//') ||
    path.includes('\\') ||
    Array.from(path).some((character) => character.charCodeAt(0) <= 32) ||
    path.split(/[/?#]/).some((part) => decodeURIComponent(part) === '..')
  )
    throw new TypeError('Expected a same-origin API path');
  return path.startsWith('/api/') ? path : '/api' + path;
}
function checkResponseStatus(status: number, body: unknown): void {
  if (status === 401) {
    notifyUnauthorized();
    throw new ApiError(terms.labels.client_login_expired, 401);
  }
  if (status < 200 || status >= 300) {
    const data = record(body),
      detail = record(data.detail),
      error = record(data.error);
    if (
      status === 409 &&
      [data.code, detail.code, error.code].some(
        (code) => code === 'workspace_changed' || code === 'WORKSPACE_CHANGED',
      )
    ) {
      setWorkspaceTransition('leaving');
      setBusinessBlocked(true);
      invalidateClientRequests();
      try {
        invalidateRequests();
      } finally {
        window.location.replace('/');
      }
      throw new ApiError(terms.labels.client_workspace_changed, 409, body);
    }
    const message =
      typeof error.message === 'string'
        ? error.message
        : typeof data.detail === 'string'
          ? data.detail
          : typeof detail.message === 'string'
            ? detail.message
            : terms.labels.client_request_failed;
    throw new ApiError(message, status, body);
  }
}
/** Same-origin JSON requests, protected until the response body has finished. */
type ResponseFormat = 'json' | 'blob';
async function request<T>(path: string, init: RequestInit, format?: ResponseFormat): Promise<T> {
  const url = apiPath(path);
  const authRequest = url.startsWith('/api/auth/');
  const personaChange = url === '/api/v2/demo/enter' || url === '/api/v2/demo/exit';
  if (!authRequest && !personaChange) assertBusinessReady();
  const generation = epoch;
  const controller = new AbortController();
  const abort = () => controller.abort();
  init.signal?.addEventListener('abort', abort, { once: true });
  if (init.signal?.aborted) controller.abort();
  const check = () => {
    if (controller.signal.aborted || generation !== epoch) throw aborted();
  };
  pending.add(controller);
  try {
    check();
    const headers = new Headers(init.headers);
    if (!authRequest)
      for (const [key, value] of Object.entries(workspaceHeaders())) if (value) headers.set(key, value);
    if (!authRequest && /^(?:\/(?:ontology|apply)(?:\/|$)|\/group(?:\/|$))/.test(window.location.pathname)) {
      const key = useScopeStore.getState().scopeKey;
      headers.set('X-Query-Scope', key === 'local' ? 'self' : key);
    }
    if (!['GET', 'HEAD', 'OPTIONS'].includes((init.method ?? 'GET').toUpperCase()))
      for (const [key, value] of Object.entries(csrfHeaders())) if (value) headers.set(key, value);
    if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type'))
      headers.set('Content-Type', 'application/json');
    const response = await fetch(url, {
      ...init,
      headers,
      credentials: 'include',
      signal: controller.signal,
    });
    check();
    let body: unknown = null;
    let parseError: unknown;
    if (response.status !== 204) {
      try {
        body = format === 'blob' && response.ok ? await response.blob() : await response.json();
      } catch (error) {
        parseError = error;
      }
    }
    check();
    checkResponseStatus(response.status, body);
    if (parseError) throw new ApiError(terms.labels.client_response_invalid, response.status);
    return body as T;
  } finally {
    pending.delete(controller);
    init.signal?.removeEventListener('abort', abort);
  }
}
export function invokeCapability<T = unknown>(
  id: string,
  body: unknown,
  options: Pick<RequestInit, 'signal'> & { idempotencyKey?: string } = {},
): Promise<T> {
  return api<T>('/v2/capabilities/' + encodeURIComponent(id) + ':invoke', {
    method: 'POST',
    body: JSON.stringify(body),
    signal: options.signal,
    ...(options.idempotencyKey && { headers: { 'Idempotency-Key': options.idempotencyKey } }),
  });
}

/** JSON and binary responses share cancellation through the complete body read. */
export function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  return request<T>(path, init);
}
export function apiBlob(path: string, init: RequestInit = {}): Promise<Blob> {
  return request<Blob>(path, init, 'blob');
}

/** Multipart uploads keep native transfer progress and obey the same session and workspace invalidations. */
export async function uploadForm<T>(
  path: string,
  data: FormData,
  onProgress: (percent: number) => void,
  signal?: AbortSignal,
): Promise<T> {
  const url = apiPath(path);
  assertBusinessReady();
  const generation = epoch;
  const xhr = new XMLHttpRequest();
  const controller = new AbortController();
  const cancel = () => controller.abort();
  const current = () => !controller.signal.aborted && !signal?.aborted && epoch === generation;
  pending.add(controller);
  const unregister = registerPendingUpload(cancel);
  signal?.addEventListener('abort', cancel, { once: true });
  try {
    return await new Promise<T>((resolve, reject) => {
      if (!current()) return reject(aborted());
      xhr.open('POST', url);
      xhr.withCredentials = true;
      xhr.timeout = 180000;
      for (const [key, value] of Object.entries({ ...csrfHeaders(), ...workspaceHeaders() }))
        if (value) xhr.setRequestHeader(key, value);
      controller.signal.addEventListener(
        'abort',
        () => {
          xhr.abort();
          reject(aborted());
        },
        { once: true },
      );
      xhr.upload.onprogress = (event) => {
        if (current() && event.lengthComputable && event.total)
          onProgress(Math.min(95, Math.round((event.loaded * 95) / event.total)));
      };
      xhr.onerror = () => reject(current() ? new Error(terms.materialLibrary.networkError) : aborted());
      xhr.ontimeout = () => reject(current() ? new Error(terms.materialLibrary.timeout) : aborted());
      xhr.onabort = () => reject(aborted());
      xhr.onload = () => {
        if (!current()) return reject(aborted());
        let body: unknown;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          /* Non-JSON errors still obey session invalidation. */
        }
        try {
          checkResponseStatus(xhr.status, body);
          if (body === undefined) throw new ApiError(terms.labels.client_response_invalid, xhr.status);
          resolve(body as T);
        } catch (error) {
          reject(error);
        }
      };
      xhr.send(data);
    });
  } finally {
    pending.delete(controller);
    signal?.removeEventListener('abort', cancel);
    unregister();
  }
}
