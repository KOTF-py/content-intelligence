import { api } from './client';

export interface ContentGap {
  id: string;
  topic: string;
  gap_type: string;
  severity: number;
  seo_opportunity: number;
  priority_score: number;
  status: string;
  evidence: Record<string, unknown>;
  sample_queries: string[];
  frequency: number;
  suggested_doc_title: string | null;
  assigned_to_user_id: string | null;
  last_activity_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface GapComment {
  id: string;
  gap_id: string;
  author_user_id: string;
  actor_user_id?: string;
  body: string;
  event_type: string;
  event_metadata?: Record<string, unknown>;
  mentioned_user_ids?: string[];
  mentions?: Array<{
    token: string;
    user_id: string;
    email: string | null;
    display_name: string | null;
    role: string;
  }>;
  unresolved_mentions?: string[];
  ambiguous_mentions?: Array<{
    token: string;
    candidates: Array<{
      user_id: string;
      email: string | null;
      display_name: string | null;
      role: string;
    }>;
  }>;
  created_at: string | null;
}

export interface GapListFilters {
  status?: string;
  gapId?: string;
  assignedToUserId?: string | null;
  unassigned?: boolean;
  skip?: number;
  limit?: number;
}

function gapPath(projectId: string, gapId?: string) {
  const base = `/api/v1/gaps/${encodeURIComponent(projectId)}`;
  return gapId ? `${base}/${encodeURIComponent(gapId)}` : base;
}

function boundedInteger(value: number, min: number, max: number) {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}

export const gapsApi = {
  list: (projectId: string, filters?: string | GapListFilters) => {
    const search = new URLSearchParams();
    const normalized = typeof filters === 'string' ? { status: filters } : filters;
    if (normalized?.status) search.set('status', normalized.status);
    if (normalized?.gapId) search.set('gap_id', normalized.gapId);
    if (normalized?.assignedToUserId) search.set('assigned_to_user_id', normalized.assignedToUserId);
    if (normalized?.unassigned) search.set('unassigned', 'true');
    if (normalized?.skip !== undefined) search.set('skip', String(boundedInteger(normalized.skip, 0, Number.MAX_SAFE_INTEGER)));
    if (normalized?.limit !== undefined) search.set('limit', String(boundedInteger(normalized.limit, 1, 100)));
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return api.get<{ gaps: ContentGap[]; total: number }>(`${gapPath(projectId)}${suffix}`);
  },
  acknowledge: (projectId: string, gapId: string) =>
    api.post(`${gapPath(projectId, gapId)}/acknowledge`),
  resolve: (projectId: string, gapId: string) =>
    api.post(`${gapPath(projectId, gapId)}/resolve`),
  update: (projectId: string, gapId: string, data: Partial<ContentGap>) =>
    api.patch(gapPath(projectId, gapId), data),
  comments: (projectId: string, gapId: string, skip = 0, limit = 50, commentId?: string | null) => {
    const search = new URLSearchParams();
    search.set('skip', String(boundedInteger(skip, 0, Number.MAX_SAFE_INTEGER)));
    search.set('limit', String(boundedInteger(limit, 1, 200)));
    const normalizedCommentId = commentId?.trim();
    if (normalizedCommentId) search.set('comment_id', normalizedCommentId);
    return api.get<{ comments: GapComment[]; total: number }>(
      `${gapPath(projectId, gapId)}/comments?${search.toString()}`
    );
  },
  addComment: (projectId: string, gapId: string, body: string) =>
    api.post<GapComment>(`${gapPath(projectId, gapId)}/comments`, { body }),
  stats: (projectId: string) =>
    api.get<{ total: number; open: number; acknowledged: number; resolved: number }>(
      `${gapPath(projectId)}/stats`
    ),
};
