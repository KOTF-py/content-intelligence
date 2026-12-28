const API_BASE = (process.env.NEXT_PUBLIC_API_URL || '').replace(/\/$/, '');
const READINESS_ENDPOINT_CHECK = 'readiness_endpoint';
const READINESS_TIMEOUT_MS = 10_000;

export interface ReadinessCheck {
  ok: boolean;
  status: string;
  critical: boolean;
  detail?: string;
  value?: unknown;
}

export interface ReadinessResponse {
  status: 'ok' | 'unready';
  service: string;
  checks: Record<string, ReadinessCheck>;
  http_status: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function endpointFailure(httpStatus: number, status: string, detail: string): ReadinessResponse {
  return {
    status: 'unready',
    service: 'csip',
    http_status: httpStatus,
    checks: {
      [READINESS_ENDPOINT_CHECK]: {
        ok: false,
        status,
        critical: true,
        detail,
      },
    },
  };
}

async function fetchReadiness(): Promise<ReadinessResponse> {
  const url = API_BASE ? `${API_BASE}/health/ready` : '/api/health/ready';
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), READINESS_TIMEOUT_MS);
  let response: Response;
  try {
    response = await fetch(url, { credentials: 'same-origin', signal: controller.signal });
  } catch {
    clearTimeout(timeoutId);
    if (controller.signal.aborted) {
      return endpointFailure(
        0,
        'timeout',
        `Readiness endpoint request timed out after ${READINESS_TIMEOUT_MS}ms.`
      );
    }
    return endpointFailure(0, 'unreachable', 'Readiness endpoint request failed.');
  }

  let body: unknown;
  try {
    body = await response.json();
  } catch {
    clearTimeout(timeoutId);
    if (controller.signal.aborted) {
      return endpointFailure(
        0,
        'timeout',
        `Readiness endpoint request timed out after ${READINESS_TIMEOUT_MS}ms.`
      );
    }
    body = null;
  }
  clearTimeout(timeoutId);

  if (!isRecord(body)) {
    return endpointFailure(
      response.status,
      response.ok ? 'invalid_response' : `http_${response.status}`,
      'Readiness endpoint did not return a valid JSON readiness payload.'
    );
  }

  const checks = isRecord(body.checks) ? body.checks as Record<string, ReadinessCheck> : {};
  if (!response.ok && Object.keys(checks).length === 0) {
    return endpointFailure(
      response.status,
      `http_${response.status}`,
      'Readiness endpoint returned an error without dependency details.'
    );
  }

  return {
    status: body.status === 'ok' ? 'ok' : 'unready',
    service: typeof body.service === 'string' ? body.service : 'csip',
    checks,
    http_status: response.status,
  };
}

export const systemApi = {
  readiness: fetchReadiness,
};
