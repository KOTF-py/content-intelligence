import { afterEach, describe, expect, it, vi } from 'vitest';
import { systemApi } from '@/lib/api/system';

describe('systemApi.readiness', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('returns a sanitized readiness failure when the endpoint is unreachable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new Error('network failed for Authorization=Bearer secret-token'))
    );

    const result = await systemApi.readiness();

    expect(result.status).toBe('unready');
    expect(result.http_status).toBe(0);
    expect(result.checks.readiness_endpoint).toEqual({
      ok: false,
      status: 'unreachable',
      critical: true,
      detail: 'Readiness endpoint request failed.',
    });
    expect(JSON.stringify(result)).not.toContain('secret-token');
  });

  it('returns a readiness endpoint check when the response is not JSON', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('bad gateway', { status: 502 }))
    );

    const result = await systemApi.readiness();

    expect(result).toEqual({
      status: 'unready',
      service: 'csip',
      http_status: 502,
      checks: {
        readiness_endpoint: {
          ok: false,
          status: 'http_502',
          critical: true,
          detail: 'Readiness endpoint did not return a valid JSON readiness payload.',
        },
      },
    });
  });

  it('returns a sanitized readiness failure when the endpoint stalls', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new Error('aborted with token=secret-token')), {
        once: true,
      });
    }));
    vi.stubGlobal('fetch', fetchMock);

    const resultPromise = systemApi.readiness();
    await vi.advanceTimersByTimeAsync(10_000);
    const result = await resultPromise;

    expect(result.status).toBe('unready');
    expect(result.http_status).toBe(0);
    expect(result.checks.readiness_endpoint).toEqual({
      ok: false,
      status: 'timeout',
      critical: true,
      detail: 'Readiness endpoint request timed out after 10000ms.',
    });
    expect(JSON.stringify(result)).not.toContain('secret-token');
    expect(fetchMock).toHaveBeenCalledWith('/api/health/ready', {
      credentials: 'same-origin',
      signal: expect.any(AbortSignal),
    });
  });

  it('returns a sanitized readiness failure when the JSON body stalls', async () => {
    vi.useFakeTimers();
    let capturedSignal: AbortSignal | undefined;
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      capturedSignal = init?.signal ?? undefined;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => new Promise((_resolve, reject) => {
          capturedSignal?.addEventListener('abort', () => reject(new Error('body token=secret-token')), {
            once: true,
          });
        }),
      } as Response);
    });
    vi.stubGlobal('fetch', fetchMock);

    const resultPromise = systemApi.readiness();
    await vi.advanceTimersByTimeAsync(10_000);
    const result = await resultPromise;

    expect(result.status).toBe('unready');
    expect(result.http_status).toBe(0);
    expect(result.checks.readiness_endpoint).toEqual({
      ok: false,
      status: 'timeout',
      critical: true,
      detail: 'Readiness endpoint request timed out after 10000ms.',
    });
    expect(JSON.stringify(result)).not.toContain('secret-token');
  });

  it('preserves backend dependency details on unready JSON responses', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'unready',
            service: 'csip',
            checks: {
              pgvector: {
                ok: false,
                status: 'missing',
                critical: true,
                detail: 'PostgreSQL vector extension is not installed',
              },
            },
          }),
          { status: 503, headers: { 'Content-Type': 'application/json' } }
        )
      )
    );

    const result = await systemApi.readiness();

    expect(result.status).toBe('unready');
    expect(result.http_status).toBe(503);
    expect(result.checks.pgvector.status).toBe('missing');
    expect(result.checks.readiness_endpoint).toBeUndefined();
  });
});
