import { api } from './client';

export interface Notification {
  id: string;
  org_id: string;
  project_id: string;
  user_id: string;
  actor_user_id: string | null;
  notification_type: string;
  title: string;
  body: string | null;
  resource_type: string;
  resource_id: string;
  event_id: string | null;
  notification_metadata: Record<string, unknown>;
  read_at: string | null;
  created_at: string | null;
}

export interface NotificationsResponse {
  notifications: Notification[];
  total: number;
  unread: number;
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

function boundedInteger(value: number, min: number, max: number) {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}

export const notificationsApi = {
  list: (params: { project_id?: string; include_read?: boolean; skip?: number; limit?: number } = {}) => {
    const search = new URLSearchParams();
    if (params.project_id) search.set('project_id', params.project_id);
    if (params.include_read !== undefined) search.set('include_read', String(params.include_read));
    if (params.skip !== undefined) search.set('skip', String(boundedInteger(params.skip, 0, Number.MAX_SAFE_INTEGER)));
    if (params.limit !== undefined) search.set('limit', String(boundedInteger(params.limit, 1, 100)));
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return api.get<NotificationsResponse>(`/api/v1/notifications${suffix}`);
  },
  markRead: (notificationId: string) =>
    api.patch<Notification>(`/api/v1/notifications/${pathSegment(notificationId)}/read`, {}),
  markAllRead: (projectId?: string) => {
    const suffix = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
    return api.post<{ updated: number }>(`/api/v1/notifications/mark-all-read${suffix}`, {});
  },
};
