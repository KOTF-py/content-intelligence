import { api } from './client';

export interface TaskStatus {
  task_id: string;
  status: 'PENDING' | 'STARTED' | 'SUCCESS' | 'FAILURE' | 'REVOKED';
  result: unknown;
  task_type?: string;
  project_id?: string | null;
  resource_type?: string | null;
  resource_id?: string | null;
  initiated_by_user_id?: string | null;
  queued_at?: string | null;
  updated_at?: string | null;
  completed_at?: string | null;
  error?: string | null;
}

export interface TaskReconcileResponse {
  status: 'ok';
  reconciled: number;
  task_ids: string[];
  stale_after_minutes: number;
  include_pending: boolean;
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

function boundedInteger(value: number, min: number, max: number) {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}

export const tasksApi = {
  list: (params?: { project_id?: string; status?: string; task_type?: string; skip?: number; limit?: number }) => {
    const search = new URLSearchParams();
    if (params?.project_id) search.set('project_id', params.project_id);
    if (params?.status) search.set('status', params.status);
    if (params?.task_type) search.set('task_type', params.task_type);
    if (params?.skip !== undefined) search.set('skip', String(boundedInteger(params.skip, 0, Number.MAX_SAFE_INTEGER)));
    if (params?.limit !== undefined) search.set('limit', String(boundedInteger(params.limit, 1, 100)));
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return api.get<{ tasks: TaskStatus[]; total: number }>(`/api/v1/tasks${suffix}`);
  },
  getStatus: (taskId: string) => api.get<TaskStatus>(`/api/v1/tasks/${pathSegment(taskId)}`),
  reconcileStale: (params?: { project_id?: string; include_pending?: boolean; limit?: number }) => {
    const search = new URLSearchParams();
    if (params?.project_id) search.set('project_id', params.project_id);
    if (params?.include_pending) search.set('include_pending', 'true');
    if (params?.limit !== undefined) search.set('limit', String(boundedInteger(params.limit, 1, 500)));
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return api.post<TaskReconcileResponse>(`/api/v1/tasks/reconcile-stale${suffix}`, {});
  },
  retry: (taskId: string) => api.post<TaskStatus>(`/api/v1/tasks/${pathSegment(taskId)}/retry`, {}),
};
