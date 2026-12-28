'use client';

import { Fragment, type FormEvent, useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  projectsApi,
  type DocumentEvent,
  type DocumentRetentionApproval,
  type IngestedDocument,
  type ProjectMember,
  type RagDocumentSearchResponse,
  type RagDocumentSearchSource,
} from '@/lib/api/projects';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { Check, ChevronLeft, ChevronRight, Download, FileText, History, Loader2, RefreshCw, RotateCcw, Search, ShieldAlert, Trash2, User, X } from 'lucide-react';
import { toast } from 'sonner';

const TRUST_OPTIONS = [
  { value: 'owned_site', label: 'Owned site' },
  { value: 'uploaded_doc', label: 'Uploaded doc' },
  { value: 'manual_url', label: 'Manual URL' },
  { value: 'competitor', label: 'Competitor' },
  { value: 'third_party', label: 'Third party' },
  { value: 'untrusted', label: 'Untrusted' },
];

const RETENTION_OPTIONS = [
  { value: 'standard', label: 'Standard' },
  { value: 'extended', label: 'Extended' },
  { value: 'permanent', label: 'Permanent' },
  { value: 'delete_after_review', label: 'Review delete' },
];

const DOCUMENT_EVENT_PAGE_SIZE = 50;
const DOCUMENT_PAGE_SIZE = 50;

function formatDate(value: string | null) {
  if (!value) return 'Not recorded';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Not recorded';
  return date.toLocaleString();
}

function displayUser(userId: string | null, members?: Map<string, ProjectMember>) {
  if (!userId) return 'Unknown';
  const member = members?.get(userId);
  if (member) return member.display_name || member.email || member.user_id;
  if (userId === 'anonymous') return 'Local anonymous user';
  if (userId === 'api') return 'API automation';
  return userId;
}

function formatBytes(value: number | null) {
  if (!value) return null;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function shortIdentifier(value: string | null) {
  if (!value) return null;
  if (value.length <= 24) return value;
  return `${value.slice(0, 14)}...${value.slice(-6)}`;
}

function dateInputValue(value: string | null) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toISOString().slice(0, 10);
}

function retentionBlocksDeletion(doc: { retention_policy: string; retention_expires_at: string | null; legal_hold: boolean }) {
  if (doc.legal_hold) return true;
  if (doc.retention_policy === 'permanent') return true;
  if (!doc.retention_expires_at) return false;
  const expiresAt = new Date(doc.retention_expires_at);
  return !Number.isNaN(expiresAt.getTime()) && expiresAt.getTime() > Date.now();
}

function displayEventType(value: string) {
  return value
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function displayApprovalStatus(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function approvalStatusClass(value: string) {
  if (value === 'approved') return 'bg-sage-100 text-sage-700';
  if (value === 'rejected') return 'bg-red-50 text-red-700';
  if (value === 'consumed') return 'bg-gray-100 text-gray-600';
  return 'bg-amber-50 text-amber-700';
}

function metadataString(value: unknown) {
  if (typeof value === 'string' && value.trim()) return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return null;
}

function optionLabel(options: { value: string; label: string }[], value: unknown) {
  const raw = metadataString(value);
  return options.find((option) => option.value === raw)?.label || raw;
}

function documentEventSummary(event: DocumentEvent) {
  const metadata = event.event_metadata || {};
  const filename = metadataString(metadata.filename);
  const chunks = metadataString(metadata.chunks);
  const deletedChunks = metadataString(metadata.deleted_chunks);
  const operation = metadataString(metadata.operation);
  const operationLabel = operation === 'updated' ? 'Updated' : null;

  if (event.event_type === 'upload') {
    return [operationLabel, filename, chunks ? `${chunks} chunks` : null].filter(Boolean).join(' - ') || 'Uploaded document';
  }
  if (event.event_type === 'manual_url_ingest') {
    return [operationLabel, metadataString(metadata.url), chunks ? `${chunks} chunks` : null].filter(Boolean).join(' - ') || 'Manual URL ingested';
  }
  if (event.event_type === 'crawl_ingest') {
    const action = metadataString(metadata.action);
    const actionLabel = action === 'updated' ? 'Updated from crawl' : action === 'created' ? 'Created from crawl' : 'Crawled';
    const crawlChunks = metadataString(metadata.chunks_created) || chunks;
    const sitemapUrl = metadataString(metadata.sitemap_url);
    return [
      actionLabel,
      metadataString(metadata.title) || metadataString(metadata.url),
      crawlChunks ? `${crawlChunks} chunks` : null,
      sitemapUrl ? `sitemap ${sitemapUrl}` : null,
    ].filter(Boolean).join(' - ') || 'Crawl ingested';
  }
  if (event.event_type === 'download') {
    return [filename, metadataString(metadata.storage_backend)].filter(Boolean).join(' - ') || 'Source downloaded';
  }
  if (event.event_type === 'source_download_failed') {
    return [
      filename,
      metadataString(metadata.storage_backend),
      metadataString(metadata.failure_stage),
      metadataString(metadata.error),
    ].filter(Boolean).join(' - ') || 'Source download failed';
  }
  if (event.event_type === 'reindex') {
    return [chunks ? `${chunks} chunks` : null, metadataString(metadata.ingest_job_id)].filter(Boolean).join(' - ') || 'Reindexed';
  }
  if (event.event_type === 'trust_update') {
    return [
      optionLabel(TRUST_OPTIONS, metadata.previous_source_trust_label),
      optionLabel(TRUST_OPTIONS, metadata.source_trust_label),
    ].filter(Boolean).join(' -> ');
  }
  if (event.event_type === 'retention_update') {
    const fields = Array.isArray(metadata.fields_changed) ? metadata.fields_changed.join(', ') : null;
    return fields || 'Retention controls updated';
  }
  if (event.event_type === 'delete') {
    if (metadata.retention_override === true) {
      return deletedChunks ? `Retention override - ${deletedChunks} chunks removed` : 'Retention override deletion';
    }
    return deletedChunks ? `${deletedChunks} chunks removed` : 'Document removed';
  }
  if (
    event.event_type === 'source_storage_delete_started' ||
    event.event_type === 'source_storage_delete' ||
    event.event_type === 'source_storage_delete_failed'
  ) {
    const status =
      event.event_type === 'source_storage_delete_started'
        ? 'Cleanup started'
        : event.event_type === 'source_storage_delete_failed'
          ? 'Cleanup failed'
          : 'Cleanup completed';
    return [status, filename, metadataString(metadata.storage_backend)].filter(Boolean).join(' - ');
  }
  return '';
}

function documentEventSourceProvenance(
  event: DocumentEvent,
  displayProjectUser: (userId: string | null) => string,
) {
  const metadata = event.event_metadata || {};
  const sourceCreatedBy = metadataString(metadata.source_created_by_user_id);
  const sourceCreatedAt = metadataString(metadata.source_created_at);
  const sourceUpdatedBy = metadataString(metadata.source_updated_by_user_id);
  const sourceUpdatedAt = metadataString(metadata.source_updated_at);
  const lines: string[] = [];

  if (sourceCreatedBy) {
    lines.push(
      `Source supplied by ${displayProjectUser(sourceCreatedBy)}${sourceCreatedAt ? ` - ${formatDate(sourceCreatedAt)}` : ''}`
    );
  }
  if (
    sourceUpdatedBy &&
    (sourceUpdatedBy !== sourceCreatedBy || sourceUpdatedAt !== sourceCreatedAt)
  ) {
    lines.push(
      `Source refreshed by ${displayProjectUser(sourceUpdatedBy)}${sourceUpdatedAt ? ` - ${formatDate(sourceUpdatedAt)}` : ''}`
    );
  }
  return lines;
}

function sourceTypeLabel(value: string) {
  if (value === 'upload') return 'Upload';
  if (value === 'crawl') return 'Site crawl';
  if (value === 'manual_url') return 'Manual URL';
  return displayEventType(value);
}

function documentStorageSummary(doc: IngestedDocument) {
  const parts = [
    doc.source_storage_backend ? `stored in ${doc.source_storage_backend}` : null,
    formatBytes(doc.source_byte_size),
    doc.source_sha256 ? `sha256:${doc.source_sha256.slice(0, 10)}` : null,
  ];
  return parts.filter(Boolean).join(' - ');
}

function ragSourceStorageSummary(source: RagDocumentSearchSource) {
  const parts = [
    source.source_storage_backend ? `stored in ${source.source_storage_backend}` : null,
    source.source_sha256 ? `sha256:${source.source_sha256.slice(0, 10)}` : null,
  ];
  return parts.filter(Boolean).join(' - ');
}

function formatSearchScore(value: number) {
  if (!Number.isFinite(value)) return 'n/a';
  return value >= 1 ? value.toFixed(2) : value.toFixed(3);
}

export function DocumentInventory({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const [documentSkip, setDocumentSkip] = useState(0);
  const [activityPageId, setActivityPageId] = useState<string | null>(null);
  const [activitySkip, setActivitySkip] = useState(0);
  const [overridePageId, setOverridePageId] = useState<string | null>(null);
  const [overrideReason, setOverrideReason] = useState('');
  const [overrideApprovalReference, setOverrideApprovalReference] = useState('');
  const [approvalReviewNotes, setApprovalReviewNotes] = useState<Record<string, string>>({});
  const [ragSearchQuery, setRagSearchQuery] = useState('');
  const [ragSearchResult, setRagSearchResult] = useState<RagDocumentSearchResponse | null>(null);

  useEffect(() => {
    setDocumentSkip(0);
    setActivityPageId(null);
    setActivitySkip(0);
    setRagSearchQuery('');
    setRagSearchResult(null);
  }, [projectId]);

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['documents', projectId, documentSkip],
    queryFn: () => projectsApi.listDocuments(projectId, documentSkip, DOCUMENT_PAGE_SIZE),
    enabled: !!projectId,
  });

  const eventsQuery = useQuery({
    queryKey: ['document-events', projectId, activityPageId, activitySkip],
    queryFn: () => projectsApi.listDocumentEvents(projectId, activityPageId as string, activitySkip, DOCUMENT_EVENT_PAGE_SIZE),
    enabled: !!projectId && !!activityPageId,
  });

  const documents = data?.documents ?? [];
  const documentTotal = data?.total ?? 0;
  const documentStart = documents.length > 0 ? documentSkip + 1 : 0;
  const documentEnd = documentSkip + documents.length;
  const hasNewerDocuments = documentSkip > 0;
  const hasOlderDocuments = documentEnd < documentTotal;
  const approvalsQuery = useQuery({
    queryKey: ['document-retention-approvals', projectId],
    queryFn: () => projectsApi.listRetentionApprovalRequests(projectId, { limit: 50 }),
    enabled: !!projectId,
  });
  const approvals = approvalsQuery.data?.approvals ?? [];
  const cleanupBacklogQuery = useQuery({
    queryKey: ['document-source-cleanup-failures', projectId],
    queryFn: () => projectsApi.listFailedDocumentSourceCleanups(projectId, 0, 10),
    enabled: !!projectId,
  });
  const cleanupBacklog = cleanupBacklogQuery.data?.events ?? [];
  const cleanupBacklogTotal = cleanupBacklogQuery.data?.total ?? 0;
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
  const displayProjectUser = (userId: string | null) => displayUser(userId, memberByUserId);

  function invalidateKnowledgeBase() {
    queryClient.invalidateQueries({ queryKey: ['documents', projectId] });
    queryClient.invalidateQueries({ queryKey: ['document-events', projectId] });
    queryClient.invalidateQueries({ queryKey: ['document-retention-approvals', projectId] });
    queryClient.invalidateQueries({ queryKey: ['document-source-cleanup-failures', projectId] });
  }

  function toggleActivity(pageId: string) {
    setActivitySkip(0);
    setActivityPageId((current) => (current === pageId ? null : pageId));
  }

  function resetRetentionOverride() {
    setOverridePageId(null);
    setOverrideReason('');
    setOverrideApprovalReference('');
  }

  const retentionMut = useMutation({
    mutationFn: ({ pageId, data }: {
      pageId: string;
      data: { retention_policy?: string | null; retention_expires_at?: string | null; legal_hold?: boolean };
    }) => projectsApi.updateDocumentRetention(projectId, pageId, data),
    onSuccess: () => {
      invalidateKnowledgeBase();
      toast.success('Retention updated');
    },
    onError: (error: Error) => toast.error(`Failed to update retention: ${error.message}`),
  });

  const trustMut = useMutation({
    mutationFn: ({ pageId, label }: { pageId: string; label: string }) =>
      projectsApi.updateDocumentTrust(projectId, pageId, label),
    onSuccess: () => {
      invalidateKnowledgeBase();
      toast.success('Trust label updated');
    },
    onError: (error: Error) => toast.error(`Failed to update trust label: ${error.message}`),
  });

  const reindexMut = useMutation({
    mutationFn: (pageId: string) => projectsApi.reindexDocument(projectId, pageId),
    onSuccess: () => {
      invalidateKnowledgeBase();
      toast.success('Document reindexed');
    },
    onError: (error: Error) => toast.error(`Failed to reindex document: ${error.message}`),
  });

  const deleteMut = useMutation({
    mutationFn: (pageId: string) => projectsApi.deleteDocument(projectId, pageId),
    onSuccess: () => {
      invalidateKnowledgeBase();
      queryClient.invalidateQueries({ queryKey: ['domains', projectId] });
      queryClient.invalidateQueries({ queryKey: ['project', projectId] });
      setActivityPageId(null);
      setDocumentSkip(0);
      toast.success('Document removed from knowledge base');
    },
    onError: (error: Error) => toast.error(`Failed to remove document: ${error.message}`),
  });

  const deleteOverrideMut = useMutation({
    mutationFn: ({ pageId, reason, approvalReference }: {
      pageId: string;
      reason: string;
      approvalReference: string;
    }) => projectsApi.deleteDocumentWithRetentionOverride(projectId, pageId, {
      override_reason: reason,
      approval_reference: approvalReference || null,
    }),
    onSuccess: () => {
      invalidateKnowledgeBase();
      queryClient.invalidateQueries({ queryKey: ['domains', projectId] });
      queryClient.invalidateQueries({ queryKey: ['project', projectId] });
      setActivityPageId(null);
      setDocumentSkip(0);
      resetRetentionOverride();
      toast.success('Protected document removed');
    },
    onError: (error: Error) => toast.error(`Failed to override retention: ${error.message}`),
  });

  const createApprovalMut = useMutation({
    mutationFn: ({ pageId, reason, approvalReference }: {
      pageId: string;
      reason: string;
      approvalReference: string;
    }) => projectsApi.createRetentionApprovalRequest(projectId, pageId, {
      reason,
      approval_reference: approvalReference || null,
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['document-retention-approvals', projectId] });
      toast.success('Approval requested');
    },
    onError: (error: Error) => toast.error(`Failed to request approval: ${error.message}`),
  });

  const reviewApprovalMut = useMutation({
    mutationFn: ({ approvalId, status, note }: {
      approvalId: string;
      status: 'approved' | 'rejected';
      note: string;
    }) => projectsApi.reviewRetentionApprovalRequest(projectId, approvalId, {
      status,
      note: note || null,
    }),
    onSuccess: (_result, variables) => {
      queryClient.invalidateQueries({ queryKey: ['document-retention-approvals', projectId] });
      setApprovalReviewNotes((current) => {
        const next = { ...current };
        delete next[variables.approvalId];
        return next;
      });
      toast.success(`Approval ${variables.status}`);
    },
    onError: (error: Error) => toast.error(`Failed to review approval: ${error.message}`),
  });

  const sourceCleanupRetryMut = useMutation({
    mutationFn: (eventId: string) => projectsApi.retryDocumentSourceCleanup(projectId, eventId),
    onSuccess: () => {
      invalidateKnowledgeBase();
      toast.success('Source cleanup retried');
    },
    onError: (error: Error) => toast.error(`Failed to retry source cleanup: ${error.message}`),
  });

  const ragSearchMut = useMutation({
    mutationFn: (query: string) => projectsApi.searchDocuments(projectId, query, 5),
    onSuccess: (result) => setRagSearchResult(result),
    onError: (error: Error) => {
      setRagSearchResult(null);
      toast.error(`Failed to search RAG citations: ${error.message}`);
    },
  });

  function deleteDocument(pageId: string, label: string) {
    if (!window.confirm(`Remove "${label}" from the knowledge base? This also removes its vector chunks.`)) {
      return;
    }
    deleteMut.mutate(pageId);
  }

  function submitRetentionOverride(pageId: string, label: string) {
    const reason = overrideReason.trim();
    const approvalReference = overrideApprovalReference.trim();
    if (!reason) {
      toast.error('Retention override reason is required');
      return;
    }
    if (!window.confirm(`Override retention and remove "${label}" from the knowledge base?`)) {
      return;
    }
    deleteOverrideMut.mutate({ pageId, reason, approvalReference });
  }

  function requestRetentionApproval(pageId: string) {
    const reason = overrideReason.trim();
    const approvalReference = overrideApprovalReference.trim();
    if (!reason) {
      toast.error('Approval request reason is required');
      return;
    }
    createApprovalMut.mutate({ pageId, reason, approvalReference });
  }

  function applyApprovalForDeletion(approval: DocumentRetentionApproval) {
    if (!approval.page_id) return;
    setOverridePageId(approval.page_id);
    setOverrideReason(approval.request_reason);
    setOverrideApprovalReference(approval.approval_reference || approval.id);
  }

  function submitRagSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const query = ragSearchQuery.trim();
    if (!query) {
      toast.error('Search query is required');
      return;
    }
    setRagSearchResult(null);
    ragSearchMut.mutate(query);
  }

  async function downloadSource(pageId: string, filename: string | null, fallbackTitle: string) {
    try {
      const result = await projectsApi.downloadDocumentSource(projectId, pageId);
      const objectUrl = URL.createObjectURL(result.blob);
      const link = document.createElement('a');
      link.href = objectUrl;
      link.download = result.filename || filename || fallbackTitle || 'document-source';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
      queryClient.invalidateQueries({ queryKey: ['document-events', projectId, pageId] });
      toast.success('Source file downloaded');
    } catch (error) {
      toast.error(`Failed to download source: ${(error as Error).message}`);
    }
  }

  return (
    <section id="documents" className="ci-panel project-section">
      <header>
        <div className="flex items-center flex-wrap gap-3">
          <h2>Knowledge Base</h2>
          {!isLoading && !isError && documentTotal > 0 && (
            <span className="project-meta">{documentTotal} {documentTotal === 1 ? 'document' : 'documents'}</span>
          )}
        </div>
        <button
          onClick={() => refetch()}
          className="p-2 hover:bg-gray-100 rounded-lg transition-colors"
          disabled={isFetching} title="Refresh documents" aria-label="Refresh documents"
        >
          <RefreshCw className={`w-4 h-4 text-gray-500 ${isFetching ? 'animate-spin' : ''}`} />
        </button>
      </header>

      {isMembersError && (
        <QueryErrorAlert
          title="Unable to resolve document contributors"
          error={membersError}
          onRetry={() => { void refetchMembers(); }}
          retryLabel="Retry contributors"
          isRetrying={isFetchingMembers}
          className="mb-4"
        />
      )}

      {approvalsQuery.isError && (
        <QueryErrorAlert
          title="Unable to load retention approvals"
          error={approvalsQuery.error}
          onRetry={() => { void approvalsQuery.refetch(); }}
          retryLabel="Retry approvals"
          isRetrying={approvalsQuery.isFetching}
          className="mb-4"
        />
      )}

      {approvals.length > 0 && (
        <div className="mb-4 border-y border-sage-100 py-3">
          <div className="mb-2 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-csip-text">Retention Approvals</h3>
              <p className="text-xs text-gray-500">{approvals.filter((approval) => approval.status === 'pending').length} pending</p>
            </div>
            <button
              type="button"
              onClick={() => approvalsQuery.refetch()}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-sage-50 hover:text-sage-700"
              title="Refresh approvals"
              aria-label="Refresh retention approvals"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${approvalsQuery.isFetching ? 'animate-spin' : ''}`} />
            </button>
          </div>
          <div className="space-y-2">
            {approvals.slice(0, 6).map((approval) => {
              const reviewNote = approvalReviewNotes[approval.id] ?? '';
              const isReviewing = reviewApprovalMut.isPending && reviewApprovalMut.variables?.approvalId === approval.id;
              return (
                <div key={approval.id} className="grid gap-2 border-t border-gray-100 pt-2 first:border-t-0 first:pt-0 md:grid-cols-[minmax(0,1fr)_150px_260px] md:items-center">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium ${approvalStatusClass(approval.status)}`}>
                        {displayApprovalStatus(approval.status)}
                      </span>
                      <span className="truncate text-sm font-medium text-csip-text">
                        {approval.document_title || approval.document_url || approval.page_id || 'Protected document'}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-gray-500">
                      {displayProjectUser(approval.requested_by_user_id)} - {approval.retention_block_reason || 'Retention-protected'}
                    </p>
                    {approval.approval_reference && (
                      <p className="mt-0.5 truncate text-[10px] text-gray-400">ref {approval.approval_reference}</p>
                    )}
                  </div>
                  <div className="text-xs text-gray-500">
                    <p>{formatDate(approval.created_at)}</p>
                    {approval.reviewed_by_user_id && (
                      <p className="text-[10px] text-gray-400">Reviewed by {displayProjectUser(approval.reviewed_by_user_id)}</p>
                    )}
                  </div>
                  {approval.status === 'pending' ? (
                    <div className="grid grid-cols-[minmax(0,1fr)_32px_32px] items-center gap-1.5">
                      <input
                        value={reviewNote}
                        onChange={(event) => setApprovalReviewNotes((current) => ({
                          ...current,
                          [approval.id]: event.target.value,
                        }))}
                        disabled={isReviewing}
                        className="min-w-0 rounded-md border border-sage-200 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:border-sage-500 disabled:opacity-50"
                        placeholder="Review note"
                        aria-label={`Review note for ${approval.document_title || approval.id}`}
                      />
                      <button
                        type="button"
                        onClick={() => reviewApprovalMut.mutate({ approvalId: approval.id, status: 'approved', note: reviewNote.trim() })}
                        disabled={isReviewing}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-sage-700 transition-colors hover:bg-sage-50 disabled:opacity-50"
                        title="Approve"
                        aria-label={`Approve retention request ${approval.id}`}
                      >
                        {isReviewing && reviewApprovalMut.variables?.status === 'approved' ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Check className="h-3.5 w-3.5" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => reviewApprovalMut.mutate({ approvalId: approval.id, status: 'rejected', note: reviewNote.trim() })}
                        disabled={isReviewing}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-red-600 transition-colors hover:bg-red-50 disabled:opacity-50"
                        title="Reject"
                        aria-label={`Reject retention request ${approval.id}`}
                      >
                        {isReviewing && reviewApprovalMut.variables?.status === 'rejected' ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <X className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  ) : approval.status === 'approved' && approval.page_id ? (
                    <div className="flex justify-end">
                      <button
                        type="button"
                        onClick={() => applyApprovalForDeletion(approval)}
                        className="inline-flex min-h-8 items-center justify-center rounded-md border border-sage-200 bg-white px-3 py-1.5 text-xs font-medium text-sage-700 transition-colors hover:bg-sage-50"
                        aria-label={`Use approved retention request ${approval.id}`}
                      >
                        Use Approval
                      </button>
                    </div>
                  ) : (
                    <p className="text-right text-xs text-gray-400">{approval.review_note || approval.status}</p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {cleanupBacklogQuery.isError && (
        <QueryErrorAlert
          title="Unable to load source cleanup backlog"
          error={cleanupBacklogQuery.error}
          onRetry={() => { void cleanupBacklogQuery.refetch(); }}
          retryLabel="Retry cleanup backlog"
          isRetrying={cleanupBacklogQuery.isFetching}
          className="mb-4"
        />
      )}

      {cleanupBacklog.length > 0 && (
        <div className="mb-4 border-y border-red-100 py-3">
          <div className="mb-2 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-csip-text">Source Cleanup Backlog</h3>
              <p className="text-xs text-gray-500">
                {cleanupBacklogTotal} failed external source cleanup{cleanupBacklogTotal === 1 ? '' : 's'}
              </p>
            </div>
            <button
              type="button"
              onClick={() => cleanupBacklogQuery.refetch()}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-red-50 hover:text-red-700"
              title="Refresh cleanup backlog"
              aria-label="Refresh source cleanup backlog"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${cleanupBacklogQuery.isFetching ? 'animate-spin' : ''}`} />
            </button>
          </div>
          <div className="space-y-2">
            {cleanupBacklog.map((event) => {
              const metadata = event.event_metadata || {};
              const label =
                metadataString(metadata.filename) ||
                metadataString(metadata.storage_key) ||
                event.document_source_id ||
                event.id;
              const isRetryingCleanup = sourceCleanupRetryMut.isPending && sourceCleanupRetryMut.variables === event.id;
              return (
                <div key={event.id} className="grid gap-2 border-t border-red-50 pt-2 first:border-t-0 first:pt-0 md:grid-cols-[minmax(0,1fr)_180px_32px] md:items-center">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-medium text-red-700">
                        Cleanup failed
                      </span>
                      <span className="truncate text-sm font-medium text-csip-text">{label}</span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-gray-500">{documentEventSummary(event)}</p>
                    {metadataString(metadata.error) && (
                      <p className="mt-0.5 truncate text-[10px] text-red-500">{metadataString(metadata.error)}</p>
                    )}
                  </div>
                  <div className="text-xs text-gray-500 md:text-right">
                    <p>{displayProjectUser(event.actor_user_id)} - {formatDate(event.created_at)}</p>
                    {event.page_id ? (
                      <p className="text-[10px] text-gray-400">Document-linked cleanup</p>
                    ) : (
                      <p className="text-[10px] text-red-500">No document row attached</p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => sourceCleanupRetryMut.mutate(event.id)}
                    disabled={isRetryingCleanup}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-red-500 transition-colors hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                    title="Retry source cleanup"
                    aria-label={`Retry source cleanup event ${event.id}`}
                  >
                    {isRetryingCleanup ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <RotateCcw className="h-3.5 w-3.5" />
                    )}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="mb-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {ragSearchResult && (
            <p className="text-xs text-gray-500">{ragSearchResult.result_count} retrieved</p>
          )}
        </div>
        <form onSubmit={submitRagSearch} className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto]">
          <input
            value={ragSearchQuery}
            type="search"
            onChange={(event) => {
              setRagSearchQuery(event.target.value);
              if (ragSearchResult) setRagSearchResult(null);
              if (ragSearchMut.isError) ragSearchMut.reset();
            }}
            disabled={ragSearchMut.isPending}
            className="ci-control min-w-0"
            placeholder="Search indexed pages and documents"
            aria-label="Search RAG citations"
          />
          <button
            type="submit"
            disabled={ragSearchMut.isPending || !ragSearchQuery.trim()}
            className="ci-primary"
            aria-label="Run RAG citation search"
          >
            {ragSearchMut.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Search className="h-4 w-4" />
            )}
            Search
          </button>
        </form>

        {ragSearchMut.isError && ragSearchQuery.trim() && (
          <QueryErrorAlert
            title="Unable to search RAG citations"
            error={ragSearchMut.error}
            onRetry={() => {
              const query = ragSearchQuery.trim();
              if (query) {
                setRagSearchResult(null);
                ragSearchMut.mutate(query);
              }
            }}
            retryLabel="Retry search"
            isRetrying={ragSearchMut.isPending}
            className="mt-3"
          />
        )}

        {ragSearchResult && (
          <div className="mt-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-semibold">Retrieved Citations</h4>
              <p className="truncate text-xs text-gray-400">Query: {ragSearchResult.query}</p>
            </div>
            {ragSearchResult.sources.length === 0 ? (
              <p className="rounded-md border border-dashed border-sage-200 px-3 py-3 text-sm text-gray-500">
                No retrieved citations matched this query.
              </p>
            ) : (
              <div className="space-y-2">
                {ragSearchResult.sources.map((source, index) => {
                  const title = source.source_label || source.heading_path || source.url || source.page_id || `Citation ${index + 1}`;
                  const storageSummary = ragSourceStorageSummary(source);
                  return (
                    <div
                      key={`${source.page_id || source.url || index}-${source.document_source_id || index}`}
                      className="grid gap-2 border-t border-sage-50 pt-2 first:border-t-0 first:pt-0 md:grid-cols-[minmax(0,1fr)_220px]"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          {source.source_type && (
                            <span className="inline-flex rounded-full bg-sage-100 px-2 py-0.5 text-[10px] font-medium text-sage-700">
                              {sourceTypeLabel(source.source_type)}
                            </span>
                          )}
                          {source.source_trust_label && (
                            <span className="inline-flex rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-medium text-gray-600">
                              {source.source_trust_label}
                            </span>
                          )}
                          <span className="text-[10px] font-medium text-gray-400">score {formatSearchScore(source.score)}</span>
                        </div>
                        <p className="mt-1 truncate text-sm font-medium text-csip-text">{title}</p>
                        {source.url && source.url !== title && (
                          <p className="truncate text-xs text-gray-500">{source.url}</p>
                        )}
                        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-gray-500">
                          {source.created_by_user_id && (
                            <span>RAG by {displayProjectUser(source.created_by_user_id)}</span>
                          )}
                          {source.source_created_by_user_id && (
                            <span>
                              Source supplied by {displayProjectUser(source.source_created_by_user_id)}
                              {source.source_created_at ? ` - ${formatDate(source.source_created_at)}` : ''}
                            </span>
                          )}
                          {source.source_updated_by_user_id && source.source_updated_by_user_id !== source.source_created_by_user_id && (
                            <span>Source refreshed by {displayProjectUser(source.source_updated_by_user_id)}</span>
                          )}
                        </div>
                      </div>
                      <div className="grid content-start gap-0.5 text-[10px] text-gray-400 md:text-right">
                        {source.page_id && (
                          <p className="truncate" title={source.page_id}>Page {shortIdentifier(source.page_id)}</p>
                        )}
                        {source.document_source_id && (
                          <p className="truncate" title={source.document_source_id}>Retained source {shortIdentifier(source.document_source_id)}</p>
                        )}
                        {source.ingest_job_id && (
                          <p className="truncate" title={source.ingest_job_id}>Ingest job {shortIdentifier(source.ingest_job_id)}</p>
                        )}
                        {storageSummary && <p className="truncate">{storageSummary}</p>}
                        {source.source_extraction_status && (
                          <p className="truncate">
                            Extraction {source.source_extraction_status}
                            {source.source_extraction_method ? ` via ${source.source_extraction_method}` : ''}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {isLoading ? (
        <div className="py-8 text-center">
          <Loader2 className="w-6 h-6 animate-spin text-gray-400 mx-auto" />
        </div>
      ) : isError ? (
        <div className="rounded-lg border border-red-100 bg-red-50 px-4 py-4 text-sm text-red-700" role="alert">
          <div className="flex items-start gap-2">
            <ShieldAlert className="mt-0.5 h-4 w-4 flex-shrink-0" />
            <div className="min-w-0 flex-1">
              <p className="font-medium">Unable to load knowledge base documents</p>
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
      ) : documents.length === 0 ? (
        <div className="py-4 text-center">
          <FileText className="w-8 h-8 text-sage-300 mx-auto mb-2" />
          <p className="text-sm font-medium text-csip-text">No documents indexed yet</p>
          <p className="text-xs text-gray-500 mt-1">Start a website crawl to index pages here.</p>
        </div>
      ) : (
        <div className="project-documents">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-gray-500 border-b border-gray-100">
                <th className="py-2 pr-4 font-medium">Document</th>
                <th className="py-2 pr-4 font-medium">Source</th>
                <th className="py-2 pr-4 font-medium">RAG Provenance</th>
                <th className="py-2 pr-4 font-medium">Indexed</th>
                <th className="py-2 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((doc) => {
                const title = doc.title || doc.source_label || doc.url;
                const isUpdatingRetention = retentionMut.isPending && retentionMut.variables?.pageId === doc.page_id;
                const isUpdatingTrust = trustMut.isPending && trustMut.variables?.pageId === doc.page_id;
                const isReindexing = reindexMut.isPending && reindexMut.variables === doc.page_id;
                const isDeleting = deleteMut.isPending && deleteMut.variables === doc.page_id;
                const isOverrideDeleting = deleteOverrideMut.isPending && deleteOverrideMut.variables?.pageId === doc.page_id;
                const retentionProtected = retentionBlocksDeletion(doc);
                const controlsDisabled = isUpdatingRetention || isUpdatingTrust || isReindexing || isDeleting || isOverrideDeleting;
                const isActivityOpen = activityPageId === doc.page_id;
                const isOverrideOpen = overridePageId === doc.page_id;
                const activityEvents = isActivityOpen ? eventsQuery.data?.events ?? [] : [];
                const activityTotal = isActivityOpen ? eventsQuery.data?.total ?? 0 : 0;
                const activityStart = activityEvents.length > 0 ? activitySkip + 1 : 0;
                const activityEnd = activitySkip + activityEvents.length;
                const hasNewerActivity = activitySkip > 0;
                const hasOlderActivity = activityEnd < activityTotal;
                return (
                  <Fragment key={doc.page_id}>
                    <tr className="border-b border-gray-50 last:border-0">
                      <td data-label="Document" className="py-3 pr-4">
                        <div className="flex items-start gap-2">
                          <FileText className="w-4 h-4 text-sage-600 mt-0.5 flex-shrink-0" />
                          <div className="min-w-0">
                            <p className="font-medium text-csip-text">{title}</p>
                            <p className="text-xs text-gray-500 truncate" title={doc.url}>{doc.url}</p>
                            <p className="text-[10px] text-gray-400 mt-0.5">
                              {doc.word_count ?? 0} words
                              {` - ${doc.chunk_count ?? 0} ${doc.chunk_count === 1 ? 'chunk' : 'chunks'}`}
                              {formatBytes(doc.source_byte_size) ? ` - ${formatBytes(doc.source_byte_size)}` : ''}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td data-label="Source" className="py-3 pr-4">
                        <span className="inline-flex px-2 py-0.5 rounded-full bg-sage-100 text-sage-700 text-xs font-medium">
                          {doc.source_type}
                        </span>
                        <select
                          value={doc.source_trust_label}
                          onChange={(event) => trustMut.mutate({ pageId: doc.page_id, label: event.target.value })}
                          disabled={controlsDisabled}
                          className="mt-1 block max-w-[180px] rounded-md border border-sage-200 bg-white px-2 py-1 text-[10px] text-gray-600 outline-none focus:border-sage-500 disabled:opacity-50"
                          aria-label={`Trust label for ${title}`}
                        >
                          {TRUST_OPTIONS.map((option) => (
                            <option key={option.value} value={option.value}>{option.label}</option>
                          ))}
                        </select>
                        <select
                          value={doc.retention_policy}
                          onChange={(event) => retentionMut.mutate({
                            pageId: doc.page_id,
                            data: { retention_policy: event.target.value },
                          })}
                          disabled={controlsDisabled}
                          className="mt-1 block max-w-[180px] rounded-md border border-sage-200 bg-white px-2 py-1 text-[10px] text-gray-600 outline-none focus:border-sage-500 disabled:opacity-50"
                          aria-label={`Retention policy for ${title}`}
                        >
                          {RETENTION_OPTIONS.map((option) => (
                            <option key={option.value} value={option.value}>{option.label}</option>
                          ))}
                        </select>
                        <div className="mt-1 flex max-w-[180px] items-center gap-1.5">
                          <input
                            type="date"
                            value={dateInputValue(doc.retention_expires_at)}
                            onChange={(event) => retentionMut.mutate({
                              pageId: doc.page_id,
                              data: {
                                retention_expires_at: event.target.value
                                  ? new Date(`${event.target.value}T00:00:00.000Z`).toISOString()
                                  : null,
                              },
                            })}
                            disabled={controlsDisabled}
                            className="min-w-0 flex-1 rounded-md border border-sage-200 bg-white px-2 py-1 text-[10px] text-gray-600 outline-none focus:border-sage-500 disabled:opacity-50"
                            aria-label={`Retention expiry for ${title}`}
                          />
                          <label className="inline-flex items-center gap-1 text-[10px] text-gray-500">
                            <input
                              type="checkbox"
                              checked={doc.legal_hold}
                              onChange={(event) => retentionMut.mutate({
                                pageId: doc.page_id,
                                data: { legal_hold: event.target.checked },
                              })}
                              disabled={controlsDisabled}
                              className="h-3 w-3 rounded border-sage-300 text-sage-600 focus:ring-sage-500 disabled:opacity-50"
                              aria-label={`Legal hold for ${title}`}
                            />
                            Hold
                          </label>
                        </div>
                        {doc.source_label && <p className="text-[10px] text-gray-500 mt-1 truncate max-w-[180px]">{doc.source_label}</p>}
                        {doc.source_sha256 && (
                          <p className="text-[10px] text-gray-400 mt-0.5 truncate max-w-[180px]">
                            {doc.source_storage_backend || 'source'} - sha256:{doc.source_sha256.slice(0, 10)}
                          </p>
                        )}
                        {doc.source_extraction_method && (
                          <p className="text-[10px] text-gray-400 mt-0.5 truncate max-w-[180px]">
                            extracted via {doc.source_extraction_method}
                          </p>
                        )}
                        {doc.source_extraction_error && (
                          <p className="text-[10px] text-red-500 mt-0.5 truncate max-w-[180px]">
                            extraction error
                          </p>
                        )}
                        {doc.sitemap_lastmod && (
                          <p className="text-[10px] text-gray-400 mt-0.5 truncate max-w-[180px]">
                            sitemap lastmod {formatDate(doc.sitemap_lastmod)}
                          </p>
                        )}
                      </td>
                      <td data-label="Source history" className="py-3 pr-4">
                        <div className="min-w-0 space-y-1.5">
                          <div
                            className="flex items-center gap-1.5 text-xs font-medium text-gray-700"
                            title={doc.created_by_user_id ? `RAG row creator: ${doc.created_by_user_id}` : undefined}
                          >
                            <User className="w-3.5 h-3.5 flex-shrink-0 text-gray-400" />
                            <span className="truncate">RAG by {displayProjectUser(doc.created_by_user_id)}</span>
                          </div>
                          <p className="text-[10px] text-gray-400">
                            RAG added {formatDate(doc.rag_added_at || doc.crawled_at)} via {sourceTypeLabel(doc.source_type)}
                          </p>
                          {doc.source_created_by_user_id && (
                            <p
                              className="text-[10px] text-gray-500"
                              title={`Source creator: ${doc.source_created_by_user_id}`}
                            >
                              Source supplied by {displayProjectUser(doc.source_created_by_user_id)}
                              {doc.source_created_at ? ` - ${formatDate(doc.source_created_at)}` : ''}
                            </p>
                          )}
                          {doc.source_updated_by_user_id && (
                            doc.source_updated_by_user_id !== doc.source_created_by_user_id ||
                            doc.source_updated_at !== doc.source_created_at
                          ) && (
                            <p
                              className="text-[10px] text-gray-500"
                              title={`Latest source supplier: ${doc.source_updated_by_user_id}`}
                            >
                              Source refreshed by {displayProjectUser(doc.source_updated_by_user_id)}
                              {doc.source_updated_at ? ` - ${formatDate(doc.source_updated_at)}` : ''}
                            </p>
                          )}
                          <div className="grid gap-0.5 text-[10px] text-gray-400">
                            {doc.ingest_job_id && (
                              <p className="truncate" title={doc.ingest_job_id}>Ingest job {shortIdentifier(doc.ingest_job_id)}</p>
                            )}
                            {doc.document_source_id && (
                              <p className="truncate" title={doc.document_source_id}>Retained source {shortIdentifier(doc.document_source_id)}</p>
                            )}
                            {documentStorageSummary(doc) && (
                              <p className="truncate">{documentStorageSummary(doc)}</p>
                            )}
                            {doc.sitemap_url && (
                              <p className="truncate" title={doc.sitemap_url}>Sitemap {doc.sitemap_url}</p>
                            )}
                          </div>
                          {doc.updated_by_user_id && doc.updated_by_user_id !== doc.created_by_user_id && (
                            <p className="text-[10px] text-gray-400">Updated by {displayProjectUser(doc.updated_by_user_id)}</p>
                          )}
                        </div>
                      </td>
                      <td data-label="Indexed" className="py-3 pr-4 text-xs text-gray-500 whitespace-nowrap">
                        <p>{formatDate(doc.last_indexed_at || doc.crawled_at)}</p>
                        {doc.last_indexed_at && (
                          <p className="text-[10px] text-gray-400 mt-0.5">Last vector index</p>
                        )}
                      </td>
                      <td data-label="Actions" className="py-3 text-right">
                        <div className="inline-flex flex-wrap items-center justify-end gap-1">
                          <button
                            onClick={() => toggleActivity(doc.page_id)}
                            className={`inline-flex items-center justify-center p-1.5 rounded-lg transition-colors ${
                              isActivityOpen
                                ? 'bg-sage-50 text-sage-700'
                                : 'text-gray-400 hover:text-sage-700 hover:bg-sage-50'
                            }`}
                            title="Activity"
                            aria-label={`Show activity for ${title}`}
                          >
                            {isActivityOpen && eventsQuery.isFetching ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <History className="w-3.5 h-3.5" />
                            )}
                          </button>
                          {doc.document_source_id && (
                            <button
                              onClick={() => downloadSource(doc.page_id, doc.source_filename, title)}
                              disabled={controlsDisabled}
                              className="inline-flex items-center justify-center p-1.5 rounded-lg text-gray-400 hover:text-sage-700 hover:bg-sage-50 disabled:opacity-50 transition-colors"
                              title="Download retained source"
                              aria-label={`Download source for ${title}`}
                            >
                              <Download className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            onClick={() => reindexMut.mutate(doc.page_id)}
                            disabled={controlsDisabled}
                            className="inline-flex items-center justify-center p-1.5 rounded-lg text-gray-400 hover:text-sage-700 hover:bg-sage-50 disabled:opacity-50 transition-colors"
                            title="Reindex document"
                            aria-label={`Reindex ${title}`}
                          >
                            <RefreshCw className={`w-3.5 h-3.5 ${isReindexing ? 'animate-spin' : ''}`} />
                          </button>
                          <button
                            onClick={() => deleteDocument(doc.page_id, title)}
                            disabled={isDeleting || isReindexing || isUpdatingRetention || retentionProtected}
                            className="inline-flex items-center justify-center p-1.5 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 disabled:opacity-50 transition-colors"
                            title={retentionProtected ? 'Retention prevents removal' : 'Remove document'}
                            aria-label={`Remove ${title}`}
                          >
                            {isDeleting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
                          </button>
                          {retentionProtected && (
                            <button
                              type="button"
                              onClick={() => {
                                if (isOverrideOpen) {
                                  resetRetentionOverride();
                                } else {
                                  setOverridePageId(doc.page_id);
                                  setOverrideReason('');
                                  setOverrideApprovalReference('');
                                }
                              }}
                              disabled={isOverrideDeleting || isReindexing || isUpdatingRetention}
                              className={`inline-flex items-center justify-center p-1.5 rounded-lg transition-colors disabled:opacity-50 ${
                                isOverrideOpen
                                  ? 'bg-red-50 text-red-700'
                                  : 'text-gray-400 hover:text-red-700 hover:bg-red-50'
                              }`}
                              title="Retention override"
                              aria-label={`Retention override for ${title}`}
                            >
                              {isOverrideDeleting ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <ShieldAlert className="w-3.5 h-3.5" />
                              )}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                    {isOverrideOpen && (
                      <tr className="border-b border-red-100">
                        <td colSpan={5} className="px-4 pb-4">
                          <div className="border-t border-red-100 bg-red-50 px-3 py-3">
                            <div className="grid gap-2 md:grid-cols-[minmax(0,1fr)_220px_auto_auto_auto] md:items-end">
                              <label className="block text-xs font-medium text-red-900">
                                Override reason
                                <input
                                  value={overrideReason}
                                  onChange={(event) => setOverrideReason(event.target.value)}
                                  disabled={isOverrideDeleting}
                                  className="mt-1 w-full rounded-md border border-red-200 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:border-red-500 disabled:opacity-50"
                                  placeholder="Required"
                                />
                              </label>
                              <label className="block text-xs font-medium text-red-900">
                                Approval reference
                                <input
                                  value={overrideApprovalReference}
                                  onChange={(event) => setOverrideApprovalReference(event.target.value)}
                                  disabled={isOverrideDeleting}
                                  className="mt-1 w-full rounded-md border border-red-200 bg-white px-2 py-1.5 text-xs text-gray-700 outline-none focus:border-red-500 disabled:opacity-50"
                                  placeholder="Required if configured"
                                />
                              </label>
                              <button
                                type="button"
                                onClick={() => requestRetentionApproval(doc.page_id)}
                                disabled={createApprovalMut.isPending && createApprovalMut.variables?.pageId === doc.page_id}
                                className="inline-flex min-h-8 items-center justify-center rounded-md border border-red-200 bg-white px-3 py-1.5 text-xs font-medium text-red-700 transition-colors hover:bg-red-100 disabled:opacity-50"
                              >
                                {createApprovalMut.isPending && createApprovalMut.variables?.pageId === doc.page_id
                                  ? 'Requesting'
                                  : 'Request Approval'}
                              </button>
                              <button
                                type="button"
                                onClick={() => submitRetentionOverride(doc.page_id, title)}
                                disabled={isOverrideDeleting}
                                className="inline-flex min-h-8 items-center justify-center rounded-md bg-red-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-red-700 disabled:opacity-50"
                              >
                                {isOverrideDeleting ? 'Removing' : 'Override'}
                              </button>
                              <button
                                type="button"
                                onClick={resetRetentionOverride}
                                disabled={isOverrideDeleting}
                                className="inline-flex min-h-8 items-center justify-center rounded-md border border-red-200 bg-white px-3 py-1.5 text-xs font-medium text-red-700 transition-colors hover:bg-red-100 disabled:opacity-50"
                              >
                                Cancel
                              </button>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                    {isActivityOpen && (
                      <tr className="border-b border-gray-100">
                        <td colSpan={5} className="px-4 pb-4">
                          <div className="border-t border-gray-100 bg-gray-50 px-3 py-2">
                            {eventsQuery.isLoading ? (
                              <div className="flex items-center gap-2 py-2 text-xs text-gray-500">
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                Loading activity
                              </div>
                            ) : eventsQuery.isError ? (
                              <QueryErrorAlert
                                title="Unable to load document activity"
                                error={eventsQuery.error}
                                onRetry={() => { void eventsQuery.refetch(); }}
                                retryLabel="Retry activity"
                                isRetrying={eventsQuery.isFetching}
                              />
                            ) : activityEvents.length === 0 ? (
                              <p className="py-2 text-xs text-gray-500">No recorded activity</p>
                            ) : (
                              <div className="space-y-2">
                                {activityEvents.map((event) => {
                                  const isRetryableCleanupFailure = event.event_type === 'source_storage_delete_failed';
                                  const isRetryingCleanup =
                                    sourceCleanupRetryMut.isPending && sourceCleanupRetryMut.variables === event.id;
                                  const sourceProvenance = documentEventSourceProvenance(event, displayProjectUser);
                                  return (
                                    <div key={event.id} className="grid grid-cols-[150px_minmax(0,1fr)_180px_32px] items-center gap-3 text-xs">
                                      <span className="font-medium text-csip-text">{displayEventType(event.event_type)}</span>
                                      <div className="min-w-0">
                                        <p className="truncate text-gray-600">{documentEventSummary(event)}</p>
                                        {sourceProvenance.map((line) => (
                                          <p key={line} className="truncate text-[10px] text-gray-400">{line}</p>
                                        ))}
                                      </div>
                                      <span className="text-right text-gray-400">
                                        {displayProjectUser(event.actor_user_id)} - {formatDate(event.created_at)}
                                      </span>
                                      {isRetryableCleanupFailure ? (
                                        <button
                                          type="button"
                                          onClick={() => sourceCleanupRetryMut.mutate(event.id)}
                                          disabled={isRetryingCleanup}
                                          className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-red-500 transition-colors hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                                          title="Retry source cleanup"
                                          aria-label={`Retry source cleanup event ${event.id}`}
                                        >
                                          {isRetryingCleanup ? (
                                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                          ) : (
                                            <RotateCcw className="h-3.5 w-3.5" />
                                          )}
                                        </button>
                                      ) : (
                                        <span aria-hidden="true" />
                                      )}
                                    </div>
                                  );
                                })}
                                {(activityTotal > DOCUMENT_EVENT_PAGE_SIZE || activitySkip > 0) && (
                                  <div className="flex items-center justify-between border-t border-gray-100 pt-2 text-xs text-gray-500">
                                    <span>
                                      Showing {activityStart}-{activityEnd} of {activityTotal} events
                                    </span>
                                    <div className="inline-flex items-center gap-1">
                                      <button
                                        type="button"
                                        onClick={() => setActivitySkip(Math.max(0, activitySkip - DOCUMENT_EVENT_PAGE_SIZE))}
                                        disabled={!hasNewerActivity || eventsQuery.isFetching}
                                        className="inline-flex h-7 items-center gap-1 rounded-md border border-gray-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-200 hover:text-sage-700 disabled:opacity-50"
                                      >
                                        <ChevronLeft className="h-3.5 w-3.5" />
                                        Newer
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => setActivitySkip(activitySkip + DOCUMENT_EVENT_PAGE_SIZE)}
                                        disabled={!hasOlderActivity || eventsQuery.isFetching}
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
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
          {(documentTotal > DOCUMENT_PAGE_SIZE || documentSkip > 0) && (
            <div className="mt-3 flex flex-wrap gap-2 items-center justify-between border-t border-gray-100 pt-3 text-xs text-gray-500">
              <span>
                Showing {documentStart}-{documentEnd} of {documentTotal} indexed documents.
              </span>
              <div className="inline-flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setDocumentSkip(Math.max(0, documentSkip - DOCUMENT_PAGE_SIZE))}
                  disabled={!hasNewerDocuments || isFetching}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-gray-200 bg-white px-2 text-xs font-medium text-gray-600 transition-colors hover:border-sage-200 hover:text-sage-700 disabled:opacity-50"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Newer
                </button>
                <button
                  type="button"
                  onClick={() => setDocumentSkip(documentSkip + DOCUMENT_PAGE_SIZE)}
                  disabled={!hasOlderDocuments || isFetching}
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
    </section>
  );
}
