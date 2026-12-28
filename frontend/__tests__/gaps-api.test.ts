import { beforeEach, describe, expect, it, vi } from 'vitest';
import { gapsApi } from '@/lib/api/gaps';
import { api } from '@/lib/api/client';

vi.mock('@/lib/api/client', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    download: vi.fn(),
  },
}));

describe('gapsApi URL construction', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('encodes list status as a query parameter', () => {
    gapsApi.list('project/1', 'open&limit=100');

    expect(api.get).toHaveBeenCalledWith('/api/v1/gaps/project%2F1?status=open%26limit%3D100');
  });

  it('encodes list pagination and ownership filters as query parameters', () => {
    gapsApi.list('project/1', {
      status: 'open',
      gapId: 'gap/2?activity=true',
      assignedToUserId: 'user/1',
      skip: 50,
      limit: 25,
    });

    expect(api.get).toHaveBeenCalledWith(
      '/api/v1/gaps/project%2F1?status=open&gap_id=gap%2F2%3Factivity%3Dtrue&assigned_to_user_id=user%2F1&skip=50&limit=25'
    );
  });

  it('bounds list pagination to backend limits', () => {
    gapsApi.list('project/1', {
      skip: -10,
      limit: 999,
    });

    expect(api.get).toHaveBeenCalledWith('/api/v1/gaps/project%2F1?skip=0&limit=100');
  });

  it('encodes gap path segments for mutations', () => {
    gapsApi.acknowledge('project/1', 'gap/2?status=resolved');

    expect(api.post).toHaveBeenCalledWith(
      '/api/v1/gaps/project%2F1/gap%2F2%3Fstatus%3Dresolved/acknowledge'
    );
  });

  it('bounds and encodes gap comment history requests', () => {
    gapsApi.comments('project/1', 'gap/2?status=resolved', -3, 999, 'comment/1?focus=true');

    expect(api.get).toHaveBeenCalledWith(
      '/api/v1/gaps/project%2F1/gap%2F2%3Fstatus%3Dresolved/comments?skip=0&limit=200&comment_id=comment%2F1%3Ffocus%3Dtrue'
    );
  });
});
