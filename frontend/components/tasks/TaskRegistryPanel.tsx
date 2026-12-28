'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, ChevronLeft, ChevronRight, Loader2, RefreshCw, RotateCcw, ServerCog } from 'lucide-react';
import { toast } from 'sonner';
import { tasksApi, type TaskReconcileResponse, type TaskStatus } from '@/lib/api/tasks';

const RETRYABLE_STATUSES = new Set(['FAILURE', 'REVOKED']);
const TASK_PAGE_SIZE = 20;
const RESULT_SUMMARY_KEYS = [
  'deleted',
  'failed',
  'matched',
  'deleted_documents',
  'failed_documents',
  'source_deleted',
  'vector_chunks_deleted',
  'pages_crawled',
  'pages_errored',
  'recommendation_count',
  'strategy_run_id',
  'crawl_run_id',
  'chunks_created',
  'result_count',
  'status',
];

function formatDate(value?: string | null) {
  if (!value) return 'Not recorded';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Not recorded';
  return date.toLocaleString();
}

function statusClass(status: TaskStatus['status']) {
  if (status === 'SUCCESS') return 'bg-sage-100 text-sage-800';
  if (status === 'FAILURE' || status === 'REVOKED') return 'bg-red-50 text-red-700';
  if (status === 'STARTED') return 'bg-blue-50 text-blue-700';
  return 'bg-gray-100 text-gray-700';
}

function taskLabel(task: TaskStatus) {
  return task.task_type?.replace(/_/g, ' ') || 'Tracked task';
}

function formatResultValue(value: unknown) {
  if (value == null) return null;
  if (typeof value === 'string') return value.trim() || null;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) return `${value.length} item${value.length === 1 ? '' : 's'}`;
  return null;
}

export function formatTaskResult(result: unknown) {
  const primitive = formatResultValue(result);
  if (primitive) return primitive;
  if (!result || typeof result !== 'object' || Array.isArray(result)) return null;

  const record = result as Record<string, unknown>;
  const preferredEntries = RESULT_SUMMARY_KEYS
    .filter((key) => Object.prototype.hasOwnProperty.call(record, key))
    .map((key) => [key, record[key]] as const);
  const fallbackEntries = Object.entries(record);
  const entries = (preferredEntries.length ? preferredEntries : fallbackEntries)
    .map(([key, value]) => [key.replace(/_/g, ' '), formatResultValue(value)] as const)
    .filter((entry): entry is readonly [string, string] => Boolean(entry[1]))
    .slice(0, 4);

  if (!entries.length) return 'Completed';
  return entries.map(([key, value]) => `${key} ${value}`).join(', ');
}

export function TaskRegistryPanel() {
  const queryClient = useQueryClient();
  const [includePending, setIncludePending] = useState(false);
  const [taskSkip, setTaskSkip] = useState(0);
  const [lastReconcile, setLastReconcile] = useState<TaskReconcileResponse | null>(null);
  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['task-runs', taskSkip],
    queryFn: () => tasksApi.list({ skip: taskSkip, limit: TASK_PAGE_SIZE }),
    refetchInterval: 30_000,
    retry: 1,
  });
  const tasks = data?.tasks ?? [];
  const taskTotal = data?.total ?? 0;
  const taskStart = tasks.length > 0 ? taskSkip + 1 : 0;
  const taskEnd = taskSkip + tasks.length;
  const hasNewerTasks = taskSkip > 0;
  const hasOlderTasks = taskEnd < taskTotal;

  const retryMut = useMutation({
    mutationFn: (taskId: string) => tasksApi.retry(taskId),
    onSuccess: () => {
      setTaskSkip(0);
      queryClient.invalidateQueries({ queryKey: ['task-runs'] });
      toast.success('Task retry queued');
    },
    onError: (error: Error) => toast.error(`Failed to retry task: ${error.message}`),
  });

  const reconcileMut = useMutation({
    mutationFn: () => tasksApi.reconcileStale({ include_pending: includePending, limit: 100 }),
    onSuccess: (result) => {
      setLastReconcile(result);
      setTaskSkip(0);
      queryClient.invalidateQueries({ queryKey: ['task-runs'] });
      toast.success(`Reconciled ${result.reconciled} stale task${result.reconciled === 1 ? '' : 's'}`);
    },
    onError: (error: Error) => toast.error(`Failed to reconcile stale tasks: ${error.message}`),
  });

  return (
    <div className="rounded-xl border border-sage-100 bg-white p-6 shadow-sm">
      <div className="mb-4 flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <ServerCog className="h-5 w-5 text-sage-700" />
          <div>
            <h2 className="font-semibold text-csip-text">Task Registry</h2>
            <p className="text-xs text-gray-500">Tracked background jobs and recovery controls</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => refetch()}
            className="inline-flex items-center justify-center rounded-lg p-2 text-gray-500 hover:bg-gray-100"
            aria-label="Refresh task registry"
          >
            <RefreshCw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            onClick={() => reconcileMut.mutate()}
            disabled={reconcileMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sage-200 px-3 py-2 text-xs font-medium text-sage-700 transition-colors hover:bg-sage-50 disabled:opacity-50"
          >
            {reconcileMut.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5" />
            )}
            Reconcile Stale
          </button>
        </div>
      </div>

      <label className="mb-4 inline-flex items-center gap-2 text-xs text-gray-600">
        <input
          type="checkbox"
          checked={includePending}
          onChange={(event) => setIncludePending(event.target.checked)}
          className="h-3.5 w-3.5 rounded border-sage-300 text-sage-600 focus:ring-sage-500"
        />
        Include pending rows after confirmed broker queue loss
      </label>
      {lastReconcile && (
        <div className="mb-4 rounded-lg border border-sage-100 bg-sage-50 px-3 py-2 text-xs text-sage-800">
          <p className="font-medium">
            Last reconcile: {lastReconcile.reconciled} stale task{lastReconcile.reconciled === 1 ? '' : 's'}
            {' '}after {lastReconcile.stale_after_minutes} minutes
            {lastReconcile.include_pending ? ', including pending rows' : ', active rows only'}.
          </p>
          {lastReconcile.task_ids.length > 0 && (
            <p className="mt-1 truncate text-sage-700">
              Task IDs: {lastReconcile.task_ids.join(', ')}
            </p>
          )}
        </div>
      )}

      {isLoading ? (
        <div className="py-6 text-center">
          <Loader2 className="mx-auto h-5 w-5 animate-spin text-gray-400" />
        </div>
      ) : isError ? (
        <div className="rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700">
          Unable to load task registry: {(error as Error).message}
        </div>
      ) : tasks.length === 0 ? (
        <div className="rounded-lg border border-dashed border-sage-200 py-6 text-center">
          <p className="text-sm font-medium text-csip-text">No tracked tasks</p>
          <p className="mt-1 text-xs text-gray-500">Background jobs will appear here after dispatch.</p>
        </div>
      ) : (
        <div className="record-list">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-100 text-left text-xs text-gray-500">
                <th className="py-2 pr-4 font-medium">Task</th>
                <th className="py-2 pr-4 font-medium">Status</th>
                <th className="py-2 pr-4 font-medium">Updated</th>
                <th className="py-2 pr-4 font-medium">Details</th>
                <th className="py-2 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {tasks.map((task) => {
                const retryable = RETRYABLE_STATUSES.has(task.status) && task.task_type !== 'crawl_domain';
                const isRetrying = retryMut.isPending && retryMut.variables === task.task_id;
                const taskResult = formatTaskResult(task.result);
                return (
                  <tr key={task.task_id} className="border-b border-gray-50 last:border-0">
                    <td data-label="Task" className="py-3 pr-4">
                      <p className="font-medium capitalize text-csip-text">{taskLabel(task)}</p>
                      <p className="mt-0.5 max-w-[220px] truncate text-[10px] text-gray-400">{task.task_id}</p>
                      {task.project_id && <p className="mt-0.5 text-[10px] text-gray-500">Project {task.project_id}</p>}
                    </td>
                    <td data-label="Status" className="py-3 pr-4">
                      <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${statusClass(task.status)}`}>
                        {task.status}
                      </span>
                    </td>
                    <td data-label="Updated" className="py-3 pr-4 text-xs text-gray-500">{formatDate(task.updated_at || task.queued_at)}</td>
                    <td data-label="Details" className="max-w-[280px] py-3 pr-4 text-xs text-gray-500">
                      {task.error ? (
                        <span className="line-clamp-2">{task.error}</span>
                      ) : taskResult ? (
                        <span className="line-clamp-2 text-sage-700">Result: {taskResult}</span>
                      ) : (
                        <span className="text-gray-300">None</span>
                      )}
                    </td>
                    <td data-label="Actions" className="py-3 text-right">
                      {retryable ? (
                        <button
                          type="button"
                          onClick={() => retryMut.mutate(task.task_id)}
                          disabled={isRetrying}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-sage-200 px-2.5 py-1.5 text-xs font-medium text-sage-700 transition-colors hover:bg-sage-50 disabled:opacity-50"
                        >
                          {isRetrying ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <RotateCcw className="h-3.5 w-3.5" />
                          )}
                          Retry
                        </button>
                      ) : (
                        <span className="text-xs text-gray-300">No action</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {(taskTotal > TASK_PAGE_SIZE || taskSkip > 0) && (
            <div className="mt-3 flex items-center justify-between border-t border-gray-100 pt-3 text-xs text-gray-500">
              <span>
                Showing {taskStart}-{taskEnd} of {taskTotal} tasks
              </span>
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setTaskSkip(Math.max(0, taskSkip - TASK_PAGE_SIZE))}
                  disabled={!hasNewerTasks || isFetching}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-gray-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-200 hover:text-sage-700 disabled:opacity-50"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Newer
                </button>
                <button
                  type="button"
                  onClick={() => setTaskSkip(taskSkip + TASK_PAGE_SIZE)}
                  disabled={!hasOlderTasks || isFetching}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-gray-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-200 hover:text-sage-700 disabled:opacity-50"
                >
                  Older
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
