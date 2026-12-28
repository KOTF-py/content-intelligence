import { useEffect, useRef } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { tasksApi } from '@/lib/api/tasks';
import { toast } from 'sonner';

type Dispatch = { task_id?: string | null; strategy_run_id?: string } & Record<string, unknown>;

function completion(result: unknown) {
  const values = result as Record<string, unknown> | null;
  if (typeof values?.topics_scored === 'number') {
    return values.topics_scored ? 'Topics scored: ' + values.topics_scored : 'No topics to score. Generate an ontology first.';
  }
  if (typeof values?.topics_created === 'number') {
    return values.topics_created ? 'Topics created: ' + values.topics_created : 'No topics created. Check your indexed content.';
  }
  if (typeof values?.enriched === 'number') {
    return values.enriched ? 'Gaps enriched: ' + values.enriched : 'No new SEO data. Check open gaps and keyword provider settings.';
  }
  return 'Task completed successfully';
}

export function usePipelineStep<TVars = void>(opts: {
  mutationFn: (vars: TVars) => Promise<Dispatch>;
  invalidateKeys: string[][];
  onComplete?: (data: Dispatch) => void;
}) {
  const client = useQueryClient();
  const scope = JSON.stringify(opts.invalidateKeys);
  const current = useRef<object | null>(null);
  useEffect(() => {
    current.current = {};
    return () => { current.current = null; };
  }, [scope]);

  const mut = useMutation({
    mutationKey: ['pipeline', scope],
    mutationFn: async (vars: TVars) => {
      const session = current.current;
      const data = await opts.mutationFn(vars);
      let result: unknown = data;
      if (data.task_id) {
        let failures = 0;
        while (session === current.current) {
          const task = await tasksApi.getStatus(data.task_id).catch(() => null);
          if (!task) {
            if (++failures >= 3) throw new Error('Status unavailable. Check the task registry in Settings before retrying.');
          } else {
            failures = 0;
            if (task.status === 'FAILURE' || task.status === 'REVOKED') {
              throw new Error('Task failed or was cancelled. Check the task registry in Settings.');
            }
            if (task.status === 'SUCCESS') {
              result = task.result;
              break;
            }
          }
          await new Promise(resolve => setTimeout(resolve, 2000));
        }
      }
      if (session === current.current) {
        opts.onComplete?.(data);
        toast.success(completion(result));
      }
    },
    onError: (error: Error) => toast.error(error.message || 'Could not start task.'),
    onSettled: () => {
      for (const key of opts.invalidateKeys) void client.invalidateQueries({ queryKey: key });
    },
  });
  return { run: mut.mutate, isRunning: mut.isPending };
}
