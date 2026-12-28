import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '@/lib/api/client';
import { adminApi } from '@/lib/api/admin';
import { getAuthToken } from '@/lib/auth/token-store';

vi.mock('@/lib/auth/token-store', () => ({
  getAuthToken: vi.fn().mockResolvedValue(null),
}));

describe('api client errors', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.clearAllMocks();
    vi.mocked(getAuthToken).mockResolvedValue(null);
  });

  it('preserves structured FastAPI detail objects on ApiError', async () => {
    const detail = {
      error: 'Project contains retention-protected documents',
      blockers: [
        {
          page_id: 'page-legal',
          title: 'Protected source',
          reason: 'Document is under legal hold',
        },
      ],
    };
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail }), {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        })
      )
    );

    await expect(api.delete('/api/v1/projects/proj-1')).rejects.toMatchObject({
      name: 'ApiError',
      message: 'Project contains retention-protected documents',
      status: 409,
      detail,
    } satisfies Partial<ApiError>);
  });

  it('redacts sensitive fields and text in client-visible API errors', async () => {
    const detail = {
      error: 'Rejected Authorization=Bearer abc123',
      password: 'super-secret',
      nested: {
        api_key: 'dfseo-key',
        message: 'Use Bearer live-token for retry',
      },
      blockers: [{ title: 'Safe blocker', reason: 'Document is under legal hold' }],
    };
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail }), {
          status: 400,
          headers: { 'Content-Type': 'application/json' },
        })
      )
    );

    await expect(api.post('/api/v1/example')).rejects.toMatchObject({
      name: 'ApiError',
      message: 'Rejected Authorization=[redacted]',
      status: 400,
      detail: {
        error: 'Rejected Authorization=[redacted]',
        password: '[redacted]',
        nested: {
          api_key: '[redacted]',
          message: 'Use Bearer [redacted] for retry',
        },
        blockers: [{ title: 'Safe blocker', reason: 'Document is under legal hold' }],
      },
    } satisfies Partial<ApiError>);
  });

  it('does not expose backend 5xx response bodies or log raw secrets', async () => {
    vi.stubEnv('NODE_ENV', 'development');
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: {
              error: 'database failed',
              password: 'postgres-password',
              authorization: 'Bearer server-token',
            },
          }),
          {
            status: 500,
            headers: { 'Content-Type': 'application/json' },
          }
        )
      )
    );

    await expect(api.get('/api/v1/example')).rejects.toMatchObject({
      name: 'ApiError',
      message: 'Server error. Please try again later.',
      status: 500,
      detail: undefined,
    } satisfies Partial<ApiError>);
    expect(consoleSpy).toHaveBeenCalledWith('[API Error] 500 GET /api/v1/example:', {
      message: 'Server error. Please try again later.',
      detail: undefined,
    });
    expect(JSON.stringify(consoleSpy.mock.calls)).not.toContain('postgres-password');
    expect(JSON.stringify(consoleSpy.mock.calls)).not.toContain('server-token');
    consoleSpy.mockRestore();
  });

  it('downloads files through same-origin fetch with bearer auth', async () => {
    vi.mocked(getAuthToken).mockResolvedValue('token-123');
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('Topic,Gap Type\nPricing,new_content\n', {
        status: 200,
        headers: {
          'Content-Disposition': 'attachment; filename="content-intelligence_gaps_proj-1.csv"',
          'X-CSIP-Source-SHA256': 'abc123',
        },
      })
    );
    vi.stubGlobal('fetch', fetchMock);

    const result = await api.download('/api/v1/reports/proj-1/csv');

    const requestInit = fetchMock.mock.calls[0][1] as RequestInit;
    const headers = requestInit.headers as Headers;
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/reports/proj-1/csv');
    expect(requestInit.credentials).toBe('same-origin');
    expect(headers.get('Authorization')).toBe('Bearer token-123');
    expect(result.filename).toBe('content-intelligence_gaps_proj-1.csv');
    expect(result.sha256).toBe('abc123');
    expect(await result.blob.text()).toBe('Topic,Gap Type\nPricing,new_content\n');
  });

  it('posts temporary retained-source cleanup requests with safe defaults', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          project_id: 'proj-1',
          org_id: 'org-1',
          storage_backend: 'filesystem',
          min_age_seconds: 3600,
          limit: 50,
          scanned: 1,
          eligible: 1,
          deleted: 1,
          already_missing: 0,
          skipped_recent: 0,
          skipped_referenced: 0,
          failed: 0,
          deleted_keys: ['document-sources/proj-1/.source.txt.123.tmp'],
          already_missing_keys: [],
          skipped_recent_keys: [],
          skipped_referenced_keys: [],
          errors: [],
          audit_event_id: 'audit-1',
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }
      )
    );
    vi.stubGlobal('fetch', fetchMock);

    await adminApi.cleanupProjectDocumentStorageTemporaryOrphans('proj-1');

    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/v1/admin/projects/proj-1/documents/storage-temporary-orphans/cleanup'
    );
    const requestInit = fetchMock.mock.calls[0][1] as RequestInit;
    expect(requestInit.method).toBe('POST');
    expect(requestInit.body).toBe(JSON.stringify({ min_age_seconds: 3600, limit: 50 }));
  });
});
