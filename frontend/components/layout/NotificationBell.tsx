'use client';

import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Bell, Check, CheckCheck, ChevronLeft, ChevronRight, Loader2, RefreshCw } from 'lucide-react';
import { notificationsApi, type Notification } from '@/lib/api/notifications';
import { toast } from 'sonner';

const NOTIFICATION_PAGE_SIZE = 10;

function formatNotificationTime(value: string | null) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString();
}

function metadataString(value: unknown) {
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

function notificationHref(notification: Notification) {
  if (notification.resource_type === 'gap') {
    const search = new URLSearchParams();
    if (notification.project_id) search.set('project_id', notification.project_id);
    const gapId = metadataString(notification.notification_metadata?.gap_id) || notification.resource_id;
    if (gapId) search.set('gap_id', gapId);
    const commentId = metadataString(notification.notification_metadata?.comment_id);
    if (commentId) search.set('comment_id', commentId);
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return `/gaps${suffix}`;
  }
  if (notification.resource_type === 'strategy_recommendation') {
    const search = new URLSearchParams();
    if (notification.project_id) search.set('project_id', notification.project_id);
    const recommendationId = metadataString(notification.notification_metadata?.recommendation_id) || notification.resource_id;
    const strategyRunId = metadataString(notification.notification_metadata?.strategy_run_id);
    if (strategyRunId) search.set('strategy_run_id', strategyRunId);
    if (recommendationId) search.set('recommendation_id', recommendationId);
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return `/reports${suffix}`;
  }
  if (notification.resource_type === 'document' || notification.resource_type === 'document_retention_approval') {
    return `/projects/${notification.project_id}`;
  }
  return '/';
}

export function NotificationBell() {
  const bell = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [skip, setSkip] = useState(0);
  const queryClient = useQueryClient();
  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['notifications', 'unread', skip],
    queryFn: () => notificationsApi.list({ include_read: false, skip, limit: NOTIFICATION_PAGE_SIZE }),
    refetchInterval: 60_000,
  });

  const notifications = data?.notifications ?? [];
  const unread = data?.unread ?? 0;
  const total = data?.total ?? 0;
  const shownStart = total === 0 ? 0 : skip + 1;
  const shownEnd = Math.min(skip + notifications.length, total);
  const hasNewer = skip > 0;
  const hasOlder = skip + NOTIFICATION_PAGE_SIZE < total;

  useEffect(() => {
    if (!data || skip === 0) return;
    if (total === 0) {
      setSkip(0);
      return;
    }
    if (skip >= total) {
      setSkip(Math.floor((total - 1) / NOTIFICATION_PAGE_SIZE) * NOTIFICATION_PAGE_SIZE);
    }
  }, [data, skip, total]);

  function invalidateNotifications() {
    queryClient.invalidateQueries({ queryKey: ['notifications'] });
  }

  const markReadMut = useMutation({
    mutationFn: (notificationId: string) => notificationsApi.markRead(notificationId),
    onSuccess: invalidateNotifications,
    onError: (error: Error) => toast.error(`Failed to mark notification read: ${error.message}`),
  });

  const markAllReadMut = useMutation({
    mutationFn: () => notificationsApi.markAllRead(),
    onSuccess: (result) => {
      setSkip(0);
      invalidateNotifications();
      toast.success(`Marked ${result.updated} notification${result.updated === 1 ? '' : 's'} read`);
    },
    onError: (error: Error) => toast.error(`Failed to mark notifications read: ${error.message}`),
  });

  return (
    <div className="rail-notifications" onKeyDown={event=>{
      if(open && event.key === 'Escape'){setOpen(false);bell.current?.focus()}
    }} onBlur={event=>{if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)}}>
      <button ref={bell}
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg border border-sage-100 bg-white text-gray-500 shadow-sm transition-colors hover:bg-sage-50 hover:text-sage-700"
        title="Notifications"
        aria-label={`Notifications${unread ? `, ${unread} unread` : ''}`}
        aria-expanded={open}
      >
        {isLoading || isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Bell className="h-4 w-4" />}
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 min-w-5 rounded-full bg-red-500 px-1.5 py-0.5 text-[10px] font-bold leading-none text-white">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-3 top-12 z-30 max-h-[65dvh] w-[min(360px,calc(100vw-2rem))] overflow-y-auto rounded-lg border border-sage-100 bg-white shadow-lg md:bottom-16 md:left-3 md:top-auto">
          <div className="flex items-center justify-between border-b border-gray-100 px-3 py-2">
            <p className="text-sm font-semibold text-csip-text">Notifications</p>
            <button
              type="button"
              onClick={() => markAllReadMut.mutate()}
              disabled={markAllReadMut.isPending || unread === 0}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-sage-700 transition-colors hover:bg-sage-50 disabled:opacity-50"
              title="Mark all read"
            >
              {markAllReadMut.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCheck className="h-3 w-3" />}
              Mark all
            </button>
          </div>

          {total > 0 && (
            <div className="flex items-center justify-between border-b border-gray-100 px-3 py-2 text-xs text-gray-500">
              <span>
                Showing {shownStart}-{shownEnd} of {total} unread
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setSkip((value) => Math.max(0, value - NOTIFICATION_PAGE_SIZE))}
                  disabled={!hasNewer}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-sage-50 hover:text-sage-700 disabled:opacity-40"
                  title="Newer notifications"
                  aria-label="Newer notifications"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setSkip((value) => value + NOTIFICATION_PAGE_SIZE)}
                  disabled={!hasOlder}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-sage-50 hover:text-sage-700 disabled:opacity-40"
                  title="Older notifications"
                  aria-label="Older notifications"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          <div className="max-h-96 overflow-y-auto">
            {isError ? (
              <div className="px-4 py-5" role="alert">
                <div className="flex items-start gap-2 rounded-lg border border-red-100 bg-red-50 px-3 py-3 text-sm text-red-700">
                  <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">Unable to load notifications</p>
                    <p className="mt-0.5 break-words text-xs text-red-600">{(error as Error).message}</p>
                    <button
                      type="button"
                      onClick={() => refetch()}
                      className="mt-2 inline-flex items-center gap-1 rounded-md border border-red-200 bg-white px-2 py-1 text-xs font-medium text-red-700 transition-colors hover:bg-red-100"
                    >
                      <RefreshCw className={`h-3 w-3 ${isFetching ? 'animate-spin' : ''}`} />
                      Retry
                    </button>
                  </div>
                </div>
              </div>
            ) : notifications.length === 0 ? (
              <p className="px-4 py-6 text-center text-sm text-gray-500">No unread notifications</p>
            ) : (
              notifications.map((notification) => {
                const isMarkingRead = markReadMut.isPending && markReadMut.variables === notification.id;
                return (
                  <div key={notification.id} className="border-b border-gray-50 px-3 py-3 last:border-0">
                    <div className="flex items-start gap-3">
                      <a href={notificationHref(notification)} className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-csip-text">{notification.title}</p>
                        {notification.body && (
                          <p className="mt-0.5 line-clamp-2 text-xs text-gray-500">{notification.body}</p>
                        )}
                        <p className="mt-1 text-[10px] text-gray-400">{formatNotificationTime(notification.created_at)}</p>
                      </a>
                      <button
                        type="button"
                        onClick={() => markReadMut.mutate(notification.id)}
                        disabled={isMarkingRead}
                        className="inline-flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-sage-50 hover:text-sage-700 disabled:opacity-50"
                        title="Mark read"
                        aria-label={`Mark notification ${notification.id} read`}
                      >
                        {isMarkingRead ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
