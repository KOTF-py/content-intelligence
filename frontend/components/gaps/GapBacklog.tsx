'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { gapsApi, type ContentGap, type GapComment } from '@/lib/api/gaps';
import { projectsApi, type ProjectMember } from '@/lib/api/projects';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import {
  AlertTriangle, CheckCircle, Eye, Loader2, RefreshCw, TrendingUp,
  MessageSquare, Send, UserPlus, X, AtSign, ChevronLeft, ChevronRight,
} from 'lucide-react';
import { toast } from 'sonner';

const GAP_PAGE_SIZE = 50;
const GAP_COMMENT_PAGE_SIZE = 50;

const STATUS_STYLES: Record<string, string> = {
  open: 'bg-red-100 text-red-700 border-red-200',
  acknowledged: 'bg-yellow-100 text-yellow-700 border-yellow-200',
  resolved: 'bg-green-100 text-green-700 border-green-200',
};

const STATUS_ICONS: Record<string, React.ReactNode> = {
  open: <AlertTriangle className="w-3.5 h-3.5" />,
  acknowledged: <Eye className="w-3.5 h-3.5" />,
  resolved: <CheckCircle className="w-3.5 h-3.5" />,
};

function formatDate(dateStr: string | null) {
  if (!dateStr) return '';
  const d = new Date(dateStr);
  const diffMs = Date.now() - d.getTime();
  const diffHrs = Math.floor(diffMs / 3600000);
  if (diffHrs < 1) return 'Just now';
  if (diffHrs < 24) return `${diffHrs}h ago`;
  const diffDays = Math.floor(diffHrs / 24);
  if (diffDays < 7) return `${diffDays}d ago`;
  return d.toLocaleDateString();
}

function memberLabel(member: ProjectMember) {
  return member.display_name || member.email || member.user_id;
}

function canOwnGap(member: ProjectMember) {
  return member.role === 'contributor' || member.role === 'editor' || member.role === 'admin';
}

function mentionAlias(member: ProjectMember) {
  const source = member.display_name || member.email?.split('@')[0] || member.user_id;
  return source.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || member.user_id;
}

function mentionToken(member: ProjectMember) {
  return `@${mentionAlias(member)}`;
}

function fieldLabel(field: string) {
  if (field === 'assigned_to_user_id') return 'Assignment';
  if (field === 'suggested_doc_title') return 'Suggested title';
  return field.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function metadataString(value: unknown) {
  if (value == null || value === '') return null;
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return null;
}

function normalizeId(value?: string | null) {
  const normalized = value?.trim();
  return normalized || null;
}

export function GapBacklog({
  projectId,
  initialGapId,
  initialCommentId,
}: {
  projectId: string;
  initialGapId?: string | null;
  initialCommentId?: string | null;
}) {
  const queryClient = useQueryClient();
  const initialTargetGapId = normalizeId(initialGapId);
  const initialTargetCommentId = initialTargetGapId ? normalizeId(initialCommentId) : null;
  const [filter, setFilter] = useState<'open' | 'acknowledged' | 'resolved' | 'all'>(initialTargetGapId ? 'all' : 'open');
  const [ownershipFilter, setOwnershipFilter] = useState('__all__');
  const [targetGapId, setTargetGapId] = useState<string | null>(initialTargetGapId);
  const [targetCommentId, setTargetCommentId] = useState<string | null>(initialTargetCommentId);
  const [activeGapId, setActiveGapId] = useState<string | null>(initialTargetGapId);
  const [gapSkip, setGapSkip] = useState(0);
  const [commentSkip, setCommentSkip] = useState(0);
  const [commentDraft, setCommentDraft] = useState('');
  const [assigneeDraft, setAssigneeDraft] = useState('');

  useEffect(() => {
    const nextTargetGapId = normalizeId(initialGapId);
    const nextTargetCommentId = nextTargetGapId ? normalizeId(initialCommentId) : null;
    setFilter(nextTargetGapId ? 'all' : 'open');
    setOwnershipFilter('__all__');
    setTargetGapId(nextTargetGapId);
    setTargetCommentId(nextTargetCommentId);
    setActiveGapId(nextTargetGapId);
    setGapSkip(0);
    setCommentSkip(0);
    setCommentDraft('');
    setAssigneeDraft('');
  }, [projectId, initialGapId, initialCommentId]);

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['gaps', projectId, filter, ownershipFilter, targetGapId, gapSkip],
    queryFn: () => gapsApi.list(projectId, {
      status: filter === 'all' ? undefined : filter,
      gapId: targetGapId || undefined,
      unassigned: ownershipFilter === '__unassigned__',
      assignedToUserId: ownershipFilter.startsWith('user:') ? ownershipFilter.slice(5) : undefined,
      skip: gapSkip,
      limit: GAP_PAGE_SIZE,
    }),
    enabled: !!projectId,
  });

  const gaps = data?.gaps || [];
  const gapTotal = data?.total ?? 0;
  const gapStart = gaps.length > 0 ? gapSkip + 1 : 0;
  const gapEnd = gapSkip + gaps.length;
  const hasNewerGaps = gapSkip > 0;
  const hasOlderGaps = gapEnd < gapTotal;
  const activeGap = gaps.find((gap) => gap.id === activeGapId);

  const {
    data: members = [],
    isFetching: isFetchingMembers,
    isError: isMembersError,
    error: membersError,
    refetch: refetchMembers,
  } = useQuery({
    queryKey: ['project-members', projectId],
    queryFn: () => projectsApi.listMembers(projectId),
    enabled: !!projectId,
  });

  const memberByUserId = new Map(members.map((member) => [member.user_id, member]));
  const assignableMembers = members.filter(canOwnGap);
  const hasProjectRoster = members.length > 0;
  const assigneeDraftValue = assigneeDraft.trim();
  const assigneeDraftCanBeSubmitted = !hasProjectRoster
    || !assigneeDraftValue
    || assignableMembers.some((member) => member.user_id === assigneeDraftValue);

  function assigneeLabel(userId: string) {
    const member = memberByUserId.get(userId);
    return member ? memberLabel(member) : userId;
  }

  function displayGapUser(userId: string | null | undefined) {
    if (!userId) return 'Unknown';
    return assigneeLabel(userId);
  }

  function changeValueLabel(field: string, value: unknown) {
    const raw = metadataString(value);
    if (!raw) return field === 'assigned_to_user_id' ? 'Unassigned' : 'None';
    if (field === 'assigned_to_user_id') return assigneeLabel(raw);
    return raw;
  }

  function activitySummary(comment: GapComment) {
    const metadata = comment.event_metadata ?? {};
    if (comment.event_type === 'status_change') {
      const from = changeValueLabel('status', metadata.from);
      const to = changeValueLabel('status', metadata.to);
      return `${comment.body}: ${from} -> ${to}`;
    }
    if (comment.event_type === 'update') {
      const changes = metadata.changes;
      if (changes && typeof changes === 'object' && !Array.isArray(changes)) {
        const entries = Object.entries(changes as Record<string, { from?: unknown; to?: unknown }>);
        const summary = entries
          .map(([field, change]) => {
            const from = changeValueLabel(field, change?.from);
            const to = changeValueLabel(field, change?.to);
            return `${fieldLabel(field)} ${from} -> ${to}`;
          })
          .join('; ');
        if (summary) return summary;
      }
    }
    return comment.body;
  }

  const {
    data: commentsData,
    isLoading: commentsLoading,
    isFetching: commentsFetching,
    isError: isCommentsError,
    error: commentsError,
    refetch: refetchComments,
  } = useQuery({
    queryKey: ['gap-comments', projectId, activeGapId, commentSkip, targetCommentId],
    queryFn: () => gapsApi.comments(projectId, activeGapId!, commentSkip, GAP_COMMENT_PAGE_SIZE, targetCommentId),
    enabled: !!projectId && !!activeGapId,
  });
  const comments = commentsData?.comments ?? [];
  const commentTotal = commentsData?.total ?? 0;
  const commentStart = comments.length > 0 ? commentSkip + 1 : 0;
  const commentEnd = commentSkip + comments.length;
  const hasNewerComments = commentSkip > 0;
  const hasOlderComments = commentEnd < commentTotal;

  function clearLinkedGap() {
    setTargetGapId(null);
    setTargetCommentId(null);
    setActiveGapId(null);
    setCommentSkip(0);
    setCommentDraft('');
    setAssigneeDraft('');
  }

  function clearLinkedActivity() {
    setTargetCommentId(null);
    setCommentSkip(0);
  }

  const ackMut = useMutation({
    mutationFn: (gapId: string) => gapsApi.acknowledge(projectId, gapId),
    onSuccess: () => {
      setGapSkip(0);
      setActiveGapId(null);
      setTargetCommentId(null);
      setCommentSkip(0);
      queryClient.invalidateQueries({ queryKey: ['gaps', projectId] });
      toast.success('Gap acknowledged');
    },
    onError: (error: Error) => toast.error(`Failed to acknowledge gap: ${error.message}`),
  });

  const resolveMut = useMutation({
    mutationFn: (gapId: string) => gapsApi.resolve(projectId, gapId),
    onSuccess: () => {
      setGapSkip(0);
      setActiveGapId(null);
      setTargetCommentId(null);
      setCommentSkip(0);
      queryClient.invalidateQueries({ queryKey: ['gaps', projectId] });
      toast.success('Gap resolved');
    },
    onError: (error: Error) => toast.error(`Failed to resolve gap: ${error.message}`),
  });

  const commentMut = useMutation({
    mutationFn: ({ gapId, body }: { gapId: string; body: string }) => gapsApi.addComment(projectId, gapId, body.trim()),
    onSuccess: () => {
      setTargetCommentId(null);
      setCommentSkip(0);
      queryClient.invalidateQueries({ queryKey: ['gap-comments', projectId, activeGapId] });
      queryClient.invalidateQueries({ queryKey: ['gaps', projectId] });
      setCommentDraft('');
      toast.success('Comment added');
    },
    onError: (error: Error) => toast.error(`Failed to add comment: ${error.message}`),
  });

  const assignMut = useMutation({
    mutationFn: ({ gapId, userId }: { gapId: string; userId: string | null }) =>
      gapsApi.update(projectId, gapId, { assigned_to_user_id: userId } as Partial<ContentGap>),
    onSuccess: () => {
      setGapSkip(0);
      setActiveGapId(null);
      setTargetCommentId(null);
      setCommentSkip(0);
      queryClient.invalidateQueries({ queryKey: ['gaps', projectId] });
      queryClient.invalidateQueries({ queryKey: ['gap-comments', projectId, activeGapId] });
      toast.success('Assignment updated');
    },
    onError: (error: Error) => toast.error(`Failed to update assignment: ${error.message}`),
  });

  function openActivity(gap: ContentGap) {
    if (targetGapId && targetGapId !== gap.id) {
      setTargetGapId(null);
      setTargetCommentId(null);
    }
    if (activeGapId === gap.id) {
      setActiveGapId(null);
      setTargetCommentId(null);
      return;
    }
    setActiveGapId(gap.id);
    if (gap.id !== targetGapId) {
      setTargetCommentId(null);
    }
    setCommentSkip(0);
    setCommentDraft('');
    setAssigneeDraft(gap.assigned_to_user_id ?? '');
  }

  function insertMention(member: ProjectMember) {
    const alias = mentionToken(member);
    setCommentDraft((current) => {
      const separator = current.trim() ? ' ' : '';
      return `${current}${separator}${alias} `;
    });
  }

  return (
    <div className="ci-panel [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 border-b border-[var(--ci-line)]">
        <div role="group" aria-label="Gap status" className="flex flex-wrap items-center gap-1">
        {(['open', 'acknowledged', 'resolved', 'all'] as const).map((f) => (
          <button
            key={f}
            onClick={() => {
              clearLinkedGap();
              setFilter(f);
              setGapSkip(0);
            }}
            aria-pressed={filter === f}
            className={`px-3 py-2 text-sm font-medium rounded-lg transition-colors ${
              filter === f
                ? 'bg-[var(--ci-tint)] text-[var(--ci-accent)]'
                : 'text-gray-500 hover:bg-[var(--ci-subtle)]'
            }`}
          >
            {f === 'all' ? 'All' : f.charAt(0).toUpperCase() + f.slice(1)}
          </button>
        ))}
        </div>
        <div className="flex min-w-0 items-center gap-2">
        <select
          value={ownershipFilter}
          onChange={(event) => {
            clearLinkedGap();
            setOwnershipFilter(event.target.value);
            setGapSkip(0);
          }}
          className="ci-control min-w-0 max-w-52"
          aria-label="Filter gaps by assignee"
        >
          <option value="__all__">Any owner</option>
          <option value="__unassigned__">Unassigned</option>
          {members.map((member) => (
            <option key={member.id} value={`user:${member.user_id}`}>
              {memberLabel(member)}
            </option>
          ))}
        </select>
        <button aria-label="Refresh gaps" onClick={() => refetch()} className="ci-secondary" disabled={isFetching}>
          <RefreshCw className={`w-4 h-4 ${isFetching ? 'animate-spin' : ''}`} />
        </button>
        </div>
      </div>
      {isMembersError && (
        <QueryErrorAlert
          title="Unable to load project members"
          error={membersError}
          onRetry={() => { void refetchMembers(); }}
          retryLabel="Retry members"
          isRetrying={isFetchingMembers}
          className="m-4"
        />
      )}

      {targetGapId && (
        <div className="flex flex-wrap items-center justify-between gap-2 bg-[var(--ci-tint)] px-4 py-3">
          <p className="text-xs font-medium text-[var(--ci-accent)]">
            Showing one gap
          </p>
          <button
            type="button"
            onClick={clearLinkedGap}
            className="inline-flex items-center gap-1 rounded-md border border-sage-200 bg-white px-2 py-1 text-xs font-medium text-sage-700 transition-colors hover:bg-sage-100"
          >
            Show all gaps
          </button>
        </div>
      )}

      {isLoading ? (
        <div className="text-center py-8"><Loader2 className="w-6 h-6 animate-spin text-gray-400 mx-auto" /></div>
      ) : isError ? (
        <div className="rounded-lg border border-red-100 bg-red-50 px-4 py-4 text-sm text-red-700" role="alert">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
            <div className="min-w-0 flex-1">
              <p className="font-medium">Unable to load knowledge gaps</p>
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
      ) : gaps.length === 0 ? (
        <section className="p-5 sm:p-7" aria-live="polite">
          <h2>{targetGapId ? 'Linked gap not found' : ownershipFilter !== '__all__' ? 'No matching gaps' :
            filter === 'open' || filter === 'all' ? 'No gaps detected' : `No ${filter} gaps`}</h2>
          {targetGapId ? (
            <p className="mt-2 text-gray-500">The link may refer to another project or a gap that has been removed.</p>
          ) : ownershipFilter !== '__all__' || !['open', 'all'].includes(filter) ? (
            <button className="ci-secondary mt-4" onClick={() => {
              setFilter('all');
              setOwnershipFilter('__all__');
              setGapSkip(0);
            }}>Show all gaps</button>
          ) : (
            <>
              <p className="mt-2 mb-5 text-gray-500 max-w-prose">
                {filter === 'open' ? 'There are no open items. ' : ''}
                Analyze coverage to find missing topics, or review the searches already bringing readers to your site.
              </p>
              <div className="flex flex-wrap gap-3">
                <Link className="ci-primary" href={`/coverage?project_id=${encodeURIComponent(projectId)}`}>Check coverage</Link>
                <Link className="ci-secondary" href={`/search?project_id=${encodeURIComponent(projectId)}`}>Review search queries</Link>
              </div>
            </>
          )}
        </section>
      ) : (
        <>
          <div className="divide-y divide-[var(--ci-line)]">
            {gaps.map((gap) => (
              <div key={gap.id} className="p-4 sm:p-5">
              <div className="flex flex-wrap items-start gap-2 justify-between mb-2">
                <div className="flex items-center gap-2">
                  <span className={`inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium rounded-full border ${STATUS_STYLES[gap.status] || ''}`}>
                    {STATUS_ICONS[gap.status]}
                    {gap.status}
                  </span>
                  <span className="text-xs text-gray-500">{formatDate(gap.created_at)}</span>
                </div>
                <div className="flex items-center gap-1 px-2 py-0.5 bg-red-50 text-red-600 rounded-full">
                  <TrendingUp className="w-3 h-3" />
                  <span className="text-xs font-bold">{gap.frequency}x asked</span>
                </div>
              </div>

              <h3 className="mb-2">{gap.topic}</h3>

              <div className="flex flex-wrap items-center gap-2 mb-2 text-xs text-gray-500">
                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full ${
                    gap.assigned_to_user_id
                      ? 'bg-sage-100 text-sage-700'
                      : 'bg-amber-50 text-amber-700'
                  }`}
                >
                  <UserPlus className="w-3 h-3" />
                  Owner: {gap.assigned_to_user_id ? assigneeLabel(gap.assigned_to_user_id) : 'Unassigned'}
                </span>
                {gap.last_activity_at && <span>Last activity {formatDate(gap.last_activity_at)}</span>}
              </div>

              {gap.priority_score > 0 && (
                <div className="mb-2 flex items-center gap-2">
                  <div className="flex-1 bg-gray-200 rounded-full h-1.5">
                    <div
                      className="bg-sage-500 rounded-full h-1.5"
                      style={{ width: `${Math.min(gap.priority_score * 100, 100)}%` }}
                    />
                  </div>
                  <span className="text-xs text-gray-500 font-medium">
                    Priority: {(gap.priority_score * 100).toFixed(0)}%
                  </span>
                </div>
              )}

              {gap.sample_queries.length > 0 && (
                <div className="mb-3">
                  <span className="text-xs text-gray-500 uppercase tracking-wider">Sample questions:</span>
                  <div className="mt-1 space-y-1">
                    {gap.sample_queries.slice(0, 3).map((q, i) => (
                      <p key={i} className="text-xs text-gray-600 pl-3 border-l-2 border-sage-200">&ldquo;{q}&rdquo;</p>
                    ))}
                  </div>
                </div>
              )}

              {gap.suggested_doc_title && (
                <div className="mb-3 p-2 bg-sage-100 rounded-lg">
                  <span className="text-xs text-sage-700 font-medium">Suggested:</span>
                  <span className="text-xs text-sage-800 ml-1">{gap.suggested_doc_title}</span>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2">
                {gap.status === 'open' && (
                  <button
                    onClick={() => ackMut.mutate(gap.id)}
                    disabled={ackMut.isPending || resolveMut.isPending}
                    className="flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-white border border-sage-200 text-csip-text rounded-lg hover:bg-sage-50 transition-colors disabled:opacity-50"
                  >
                    {ackMut.isPending ? <Loader2 className="w-3 h-3 animate-spin" /> : <Eye className="w-3 h-3" />} Acknowledge
                  </button>
                )}
                {gap.status === 'acknowledged' && (
                  <button
                    onClick={() => resolveMut.mutate(gap.id)}
                    disabled={resolveMut.isPending || ackMut.isPending}
                    className="flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-green-600 text-white rounded-lg hover:bg-green-700 transition-colors disabled:opacity-50"
                  >
                    {resolveMut.isPending ? <Loader2 className="w-3 h-3 animate-spin" /> : <CheckCircle className="w-3 h-3" />} Resolve
                  </button>
                )}
                <button
                  aria-expanded={activeGapId === gap.id}
                  onClick={() => openActivity(gap)}
                  className="flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-white border border-gray-200 text-csip-text rounded-lg hover:bg-gray-50 transition-colors"
                >
                  {activeGapId === gap.id ? <X className="w-3 h-3" /> : <MessageSquare className="w-3 h-3" />}
                  Activity
                </button>
              </div>

              {activeGapId === gap.id && (
                <div className="mt-3 pt-3 border-t border-sage-100">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold text-csip-text">Team Activity</p>
                      <p className="text-xs text-gray-500">
                        Current owner: {gap.assigned_to_user_id ? assigneeLabel(gap.assigned_to_user_id) : 'Unassigned'}
                      </p>
                    </div>
                    {commentsFetching && <Loader2 className="h-3.5 w-3.5 animate-spin text-gray-400" />}
                  </div>
	                  <div className="flex flex-wrap gap-2 mb-3">
	                    {!isMembersError && members.length > 0 ? (
	                      <select
	                        value={assigneeDraft}
	                        onChange={(e) => setAssigneeDraft(e.target.value)}
	                        className="min-w-0 flex-1 px-3 py-2 border border-sage-200 rounded-lg text-xs focus:ring-2 focus:ring-sage-500/20 outline-none bg-white"
                          aria-label={`Assign owner for ${gap.topic}`}
	                      >
	                        <option value="">Unassigned</option>
	                        {assigneeDraftValue && !assigneeDraftCanBeSubmitted && (
	                          <option value={assigneeDraftValue} disabled>
	                            Current owner cannot be assigned · viewer
	                          </option>
	                        )}
	                        {assignableMembers.map((member) => (
	                          <option key={member.id} value={member.user_id}>
	                            {memberLabel(member)} · {member.role}
	                          </option>
	                        ))}
	                      </select>
	                    ) : !isMembersError ? (
	                      <input
	                        value={assigneeDraft}
	                        onChange={(e) => setAssigneeDraft(e.target.value)}
	                        placeholder="User ID (no project roster)"
	                        className="min-w-0 flex-1 px-3 py-2 border border-sage-200 rounded-lg text-xs focus:ring-2 focus:ring-sage-500/20 outline-none bg-white"
                          aria-label={`Assign owner for ${gap.topic}`}
	                      />
	                    ) : (
	                      <div className="flex-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
	                        Assignment unavailable until project members load.
	                      </div>
	                    )}
	                    <button
	                      onClick={() => assignMut.mutate({ gapId: gap.id, userId: assigneeDraft.trim() || null })}
                      disabled={assignMut.isPending || isMembersError || !assigneeDraftCanBeSubmitted}
                      className="px-3 py-2 bg-sage-500 text-white rounded-lg text-xs font-medium hover:bg-sage-600 disabled:opacity-50"
                    >
                      {assignMut.isPending ? <Loader2 className="w-3 h-3 animate-spin" /> : 'Assign'}
                    </button>
                  </div>

                  {targetCommentId && (
                    <div className="mb-3 flex items-center justify-between gap-3 rounded-lg border border-sage-100 bg-sage-50 px-3 py-2">
                      <p className="min-w-0 truncate text-xs font-medium text-sage-800">
                        Showing linked activity {targetCommentId}
                      </p>
                      <button
                        type="button"
                        onClick={clearLinkedActivity}
                        className="inline-flex items-center gap-1 rounded-md border border-sage-200 bg-white px-2 py-1 text-xs font-medium text-sage-700 transition-colors hover:bg-sage-100"
                      >
                        Show all activity
                      </button>
                    </div>
                  )}

                  {commentsLoading ? (
                    <div className="py-3 text-center">
                      <Loader2 className="w-4 h-4 animate-spin text-gray-400 mx-auto" />
                    </div>
                  ) : isCommentsError ? (
                    <QueryErrorAlert
                      title="Unable to load gap activity"
                      error={commentsError}
                      onRetry={() => { void refetchComments(); }}
                      retryLabel="Retry activity"
                      isRetrying={commentsFetching}
                      className="mb-3"
                    />
                  ) : comments.length === 0 ? (
                    <p className="text-xs text-gray-500 mb-3">
                      {targetCommentId ? 'Linked activity not found.' : 'No activity yet.'}
                    </p>
                  ) : (
                    <div className="mb-3">
                      <div className="space-y-2 max-h-52 overflow-y-auto pr-1">
                        {comments.map((comment) => (
                          <div
                            key={comment.id}
                            aria-current={targetCommentId === comment.id ? 'true' : undefined}
                            className={`text-xs ${targetCommentId === comment.id ? 'rounded-lg border border-sage-200 bg-white px-2 py-2 shadow-sm' : ''}`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-csip-text">
                                {displayGapUser(comment.actor_user_id ?? comment.author_user_id)}
                              </span>
                              <span className="text-xs text-gray-400">{formatDate(comment.created_at)}</span>
                            </div>
                            <p className="text-gray-600 mt-0.5">{activitySummary(comment)}</p>
                            {(comment.mentions ?? []).length > 0 && (
                              <div className="mt-1 flex flex-wrap gap-1">
                                {(comment.mentions ?? []).map((mention) => (
                                  <span
                                    key={`${comment.id}-${mention.user_id}`}
                                    className="inline-flex items-center gap-1 rounded-full bg-sage-100 px-1.5 py-0.5 text-xs font-medium text-sage-700"
                                  >
                                    <AtSign className="h-2.5 w-2.5" />
                                    {mention.display_name || mention.email || mention.user_id}
                                  </span>
                                ))}
                              </div>
                            )}
                            {(comment.unresolved_mentions ?? []).length > 0 && (
                              <p className="mt-1 text-xs text-amber-700">
                                Unresolved: {(comment.unresolved_mentions ?? []).map((token) => `@${token}`).join(', ')}
                              </p>
                            )}
                            {(comment.ambiguous_mentions ?? []).length > 0 && (
                              <p className="mt-1 text-xs text-amber-700">
                                Ambiguous: {(comment.ambiguous_mentions ?? []).map((mention) => {
                                  const candidateCount = mention.candidates?.length ?? 0;
                                  return `@${mention.token}${candidateCount ? ` (${candidateCount} matches)` : ''}`;
                                }).join(', ')}
                              </p>
                            )}
                            {comment.event_type !== 'comment' && (
                              <span className="inline-flex mt-1 px-1.5 py-0.5 rounded bg-gray-100 text-xs text-gray-500">
                                {comment.event_type}
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                      {(commentTotal > GAP_COMMENT_PAGE_SIZE || commentSkip > 0) && (
                        <div className="mt-2 flex items-center justify-between border-t border-sage-100 pt-2 text-xs text-gray-500">
                          <span>
                            Showing {commentStart}-{commentEnd} of {commentTotal} activity items
                          </span>
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => setCommentSkip(Math.max(0, commentSkip - GAP_COMMENT_PAGE_SIZE))}
                              disabled={!hasNewerComments || commentsFetching}
                              className="inline-flex h-7 items-center gap-1 rounded-md border border-sage-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-300 hover:text-sage-700 disabled:opacity-50"
                            >
                              <ChevronLeft className="h-3.5 w-3.5" />
                              Newer
                            </button>
                            <button
                              type="button"
                              onClick={() => setCommentSkip(commentSkip + GAP_COMMENT_PAGE_SIZE)}
                              disabled={!hasOlderComments || commentsFetching}
                              className="inline-flex h-7 items-center gap-1 rounded-md border border-sage-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-300 hover:text-sage-700 disabled:opacity-50"
                            >
                              Older
                              <ChevronRight className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  <div className="flex gap-2">
                    <input
                      value={commentDraft}
                      onChange={(e) => setCommentDraft(e.target.value)}
                      placeholder="Add a note for the team. Use roster chips to mention teammates."
                      className="min-w-0 flex-1 px-3 py-2 border border-sage-200 rounded-lg text-xs focus:ring-2 focus:ring-sage-500/20 outline-none bg-white"
                      aria-label={`Add team note for ${gap.topic}`}
                    />
                    <button
                      onClick={() => activeGap && commentMut.mutate({ gapId: activeGap.id, body: commentDraft })}
                      disabled={!commentDraft.trim() || commentMut.isPending}
                      className="px-3 py-2 bg-csip-gold text-white rounded-lg text-xs font-medium hover:bg-amber-600 disabled:opacity-50"
                      aria-label={`Submit team note for ${gap.topic}`}
                    >
                      {commentMut.isPending ? <Loader2 className="w-3 h-3 animate-spin" /> : <Send className="w-3 h-3" />}
                    </button>
                  </div>
                  {!isMembersError && members.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {members.slice(0, 6).map((member) => (
                        <button
                          key={member.id}
                          type="button"
                          onClick={() => insertMention(member)}
                          className="inline-flex items-center gap-1 rounded-full border border-sage-200 bg-white px-2 py-0.5 text-xs font-medium text-sage-700 hover:bg-sage-50"
                          title={`Insert ${mentionToken(member)}`}
                          aria-label={`Mention ${memberLabel(member)} as ${mentionToken(member)}`}
                        >
                          <AtSign className="h-2.5 w-2.5" />
                          <span>{memberLabel(member)}</span>
                          <span className="text-sage-500">{mentionToken(member)}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
              </div>
            ))}
          </div>
          {(gapTotal > GAP_PAGE_SIZE || gapSkip > 0) && (
            <div className="mt-4 flex items-center justify-between border-t border-sage-100 pt-3 text-xs text-gray-500">
              <span>
                Showing {gapStart}-{gapEnd} of {gapTotal} gaps
              </span>
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    setActiveGapId(null);
                    setCommentSkip(0);
                    setGapSkip(Math.max(0, gapSkip - GAP_PAGE_SIZE));
                  }}
                  disabled={!hasNewerGaps || isLoading}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-sage-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-300 hover:text-sage-700 disabled:opacity-50"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Newer
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setActiveGapId(null);
                    setCommentSkip(0);
                    setGapSkip(gapSkip + GAP_PAGE_SIZE);
                  }}
                  disabled={!hasOlderGaps || isLoading}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-sage-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-300 hover:text-sage-700 disabled:opacity-50"
                >
                  Older
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
