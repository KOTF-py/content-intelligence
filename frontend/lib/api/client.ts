import { getAuthToken } from '@/lib/auth/token-store';

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || '').replace(/\/$/, '');
const DEFAULT_API_TIMEOUT_MS = 30_000;
const REDACTED_VALUE = '[redacted]';
const SENSITIVE_KEY_PATTERN = /(authorization|cookie|password|secret|token|api[_-]?key|access[_-]?key|refresh[_-]?token|session|credential|private[_-]?key|dsn)/i;

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function redactSensitiveText(value: string) {
  return value
    .replace(
      /\b(password|secret|token|api[_-]?key|authorization|cookie)=((Bearer|Basic)\s+)?[^&\s]+/gi,
      (_match, label) => `${label}=${REDACTED_VALUE}`
    )
    .replace(/\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+/gi, (_match, scheme) => `${scheme} ${REDACTED_VALUE}`);
}

function sanitizeErrorDetail(value: unknown, depth = 0): unknown {
  if (depth > 8) return '[truncated]';
  if (typeof value === 'string') return redactSensitiveText(value);
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return value.map((item) => sanitizeErrorDetail(item, depth + 1));

  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>).map(([key, item]) => [
      key,
      SENSITIVE_KEY_PATTERN.test(key) ? REDACTED_VALUE : sanitizeErrorDetail(item, depth + 1),
    ])
  );
}

function errorMessageFromBody(status: number, text: string) {
  if (status >= 500) {
    return { message: 'Server error. Please try again later.', detail: undefined };
  }

  let message = `Request failed (${status})`;
  let detail: unknown = undefined;
  try {
    const body = JSON.parse(text);
    detail = sanitizeErrorDetail(body.detail ?? body);
    if (typeof detail === 'string') {
      message = detail;
    } else if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      const structuredDetail = detail as Record<string, unknown>;
      if (typeof structuredDetail.error === 'string') {
        message = structuredDetail.error;
      } else if (typeof structuredDetail.message === 'string') {
        message = structuredDetail.message;
      }
    }
  } catch {
    // Non-JSON error response - use generic message.
  }
  return { message, detail };
}

function buildRequestSignal(baseSignal: AbortSignal | undefined) {
  const controller = new AbortController();
  const abortFromParent = () => controller.abort();
  const timeoutId = setTimeout(() => controller.abort(), DEFAULT_API_TIMEOUT_MS);

  if (baseSignal) {
    if (baseSignal.aborted) {
      controller.abort();
    } else {
      baseSignal.addEventListener('abort', abortFromParent, { once: true });
    }
  }

  return {
    signal: controller.signal,
    cleanup: () => {
      clearTimeout(timeoutId);
      if (baseSignal) baseSignal.removeEventListener('abort', abortFromParent);
    },
    didTimeout: () => !baseSignal?.aborted && controller.signal.aborted,
  };
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;
  const method = init?.method || 'GET';
  // Validate that absolute URLs point to our API
  if (path.startsWith('http')) {
    const allowed = API_BASE ? new URL(API_BASE).origin : '';
    const target = new URL(path).origin;
    if (target !== allowed) {
      throw new Error(`API client: refusing to fetch external URL: ${target}`);
    }
  }
  const authToken = await getAuthToken();
  const headers = new Headers(init?.headers);
  if (!(init?.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (authToken) {
    headers.set('Authorization', `Bearer ${authToken}`);
  }

  const { signal, cleanup, didTimeout } = buildRequestSignal(init?.signal ?? undefined);

  let res: Response;
  try {
    res = await fetch(url, {
      ...init,
      headers,
      credentials: 'same-origin',
      signal,
    });
  } catch (error) {
    cleanup();
    if (didTimeout()) {
      throw new Error(`API request timed out after ${DEFAULT_API_TIMEOUT_MS}ms`);
    }
    throw error;
  }
  cleanup();

  if (!res.ok) {
    if (res.status === 401 && process.env.NEXT_PUBLIC_CSIP_AUTH === 'local' && typeof window !== 'undefined') {
      window.dispatchEvent(new Event('csip-signed-out'));
    }
    const text = await res.text().catch(() => '');
    const { message, detail } = errorMessageFromBody(res.status, text);
    if (process.env.NODE_ENV === 'development') {
      console.error(`[API Error] ${res.status} ${method} ${redactSensitiveText(path)}:`, { message, detail });
    }
    throw new ApiError(message, res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

function parseDownloadFilename(contentDisposition: string | null) {
  if (!contentDisposition) return null;
  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].replace(/^"|"$/g, ''));
    } catch {
      return utf8Match[1].replace(/^"|"$/g, '');
    }
  }
  const filenameMatch = contentDisposition.match(/filename="?([^";]+)"?/i);
  return filenameMatch?.[1] ?? null;
}

async function apiDownload(path: string): Promise<{ blob: Blob; filename: string | null; sha256: string | null }> {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;
  if (path.startsWith('http')) {
    const allowed = API_BASE ? new URL(API_BASE).origin : '';
    const target = new URL(path).origin;
    if (target !== allowed) {
      throw new Error(`API client: refusing to fetch external URL: ${target}`);
    }
  }

  const authToken = await getAuthToken();
  const headers = new Headers();
  if (authToken) {
    headers.set('Authorization', `Bearer ${authToken}`);
  }

  const { signal, cleanup, didTimeout } = buildRequestSignal(undefined);
  let res: Response;
  try {
    res = await fetch(url, {
      headers,
      credentials: 'same-origin',
      signal,
    });
  } catch (error) {
    cleanup();
    if (didTimeout()) {
      throw new Error(`API request timed out after ${DEFAULT_API_TIMEOUT_MS}ms`);
    }
    throw error;
  }
  cleanup();

  if (!res.ok) {
    if (res.status === 401 && process.env.NEXT_PUBLIC_CSIP_AUTH === 'local' && typeof window !== 'undefined') {
      window.dispatchEvent(new Event('csip-signed-out'));
    }
    const text = await res.text().catch(() => '');
    const { message, detail } = errorMessageFromBody(res.status, text);
    throw new ApiError(message, res.status, detail);
  }

  return {
    blob: await res.blob(),
    filename: parseDownloadFilename(res.headers.get('Content-Disposition')),
    sha256: res.headers.get('X-CSIP-Source-SHA256'),
  };
}

export const api = {
  get: <T>(path: string) => apiFetch<T>(path),
  post: <T>(path: string, body?: unknown) =>
    apiFetch<T>(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined }),
  patch: <T>(path: string, body?: unknown) =>
    apiFetch<T>(path, { method: 'PATCH', body: body ? JSON.stringify(body) : undefined }),
  delete: <T>(path: string, body?: unknown) =>
    apiFetch<T>(path, { method: 'DELETE', body: body ? JSON.stringify(body) : undefined }),
  download: (path: string) => apiDownload(path),
};
