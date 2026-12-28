import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import React from 'react';
import { ApiError } from '@/lib/api/client';

const nextNavigationState = vi.hoisted(() => ({
  searchParams: new URLSearchParams(),
}));

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

// next/link -- render a plain <a> so we can assert href
vi.mock('next/link', () => ({
  __esModule: true,
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));

// next/navigation
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  usePathname: () => '/',
  useSearchParams: () => nextNavigationState.searchParams,
  useParams: () => ({ projectId: 'proj-1' }),
}));

beforeEach(() => {
  nextNavigationState.searchParams = new URLSearchParams();
});

const mockToastSuccess = vi.fn();
const mockToastError = vi.fn();
vi.mock('sonner', () => ({
  toast: {
    success: (...args: unknown[]) => mockToastSuccess(...args),
    error: (...args: unknown[]) => mockToastError(...args),
  },
  Toaster: () => null,
}));

// Auth token store (used by the API client)
vi.mock('@/lib/auth/token-store', () => ({
  getAuthToken: vi.fn().mockResolvedValue('mock-token'),
  registerAuthTokenGetter: vi.fn(),
  clearAuthTokenGetter: vi.fn(),
}));

// API modules -- return controlled data from each test via mockResolvedValue
const mockCoverageHeatmap = vi.fn();
const mockCoverageAnalyze = vi.fn();
const mockCoverageGetOntology = vi.fn();
const mockCoverageGenerateOntology = vi.fn();
vi.mock('@/lib/api/coverage', () => ({
  coverageApi: {
    heatmap: (...args: unknown[]) => mockCoverageHeatmap(...args),
    analyze: (...args: unknown[]) => mockCoverageAnalyze(...args),
    getOntology: (...args: unknown[]) => mockCoverageGetOntology(...args),
    generateOntology: (...args: unknown[]) => mockCoverageGenerateOntology(...args),
  },
}));

const mockSeoOpportunities = vi.fn();
const mockSeoEnrich = vi.fn();
vi.mock('@/lib/api/seo', () => ({
  seoApi: {
    opportunities: (...args: unknown[]) => mockSeoOpportunities(...args),
    enrich: (...args: unknown[]) => mockSeoEnrich(...args),
  },
}));

const mockCompetitorsList = vi.fn();
const mockCompetitorsAdd = vi.fn();
const mockCompetitorsUpdate = vi.fn();
const mockCompetitorsAnalyze = vi.fn();
const mockCompetitorsComparison = vi.fn();
const mockCompetitorsDelete = vi.fn();
vi.mock('@/lib/api/competitors', () => ({
  competitorsApi: {
    list: (...args: unknown[]) => mockCompetitorsList(...args),
    add: (...args: unknown[]) => mockCompetitorsAdd(...args),
    update: (...args: unknown[]) => mockCompetitorsUpdate(...args),
    analyze: (...args: unknown[]) => mockCompetitorsAnalyze(...args),
    comparison: (...args: unknown[]) => mockCompetitorsComparison(...args),
    delete: (...args: unknown[]) => mockCompetitorsDelete(...args),
  },
}));

const mockGapsList = vi.fn();
const mockGapsAcknowledge = vi.fn();
const mockGapsResolve = vi.fn();
const mockGapsUpdate = vi.fn();
const mockGapsComments = vi.fn();
const mockGapsAddComment = vi.fn();
vi.mock('@/lib/api/gaps', () => ({
  gapsApi: {
    list: (...args: unknown[]) => mockGapsList(...args),
    acknowledge: (...args: unknown[]) => mockGapsAcknowledge(...args),
    resolve: (...args: unknown[]) => mockGapsResolve(...args),
    update: (...args: unknown[]) => mockGapsUpdate(...args),
    comments: (...args: unknown[]) => mockGapsComments(...args),
    addComment: (...args: unknown[]) => mockGapsAddComment(...args),
  },
}));

const mockProjectMembersList = vi.fn();
const mockProjectMembersAdd = vi.fn();
const mockProjectMembersUpdate = vi.fn();
const mockProjectMembersDelete = vi.fn();
const mockProjectsList = vi.fn();
const mockProjectsGet = vi.fn();
const mockProjectsCreate = vi.fn();
const mockProjectsDelete = vi.fn();
const mockProjectsListDomains = vi.fn();
const mockProjectsAddDomain = vi.fn();
const mockProjectsUpdateDomain = vi.fn();
const mockProjectsListCrawlRuns = vi.fn();
const mockProjectsRetryCrawlRun = vi.fn();
const mockProjectsListDocuments = vi.fn();
const mockProjectsSearchDocuments = vi.fn();
const mockProjectsReindexDocument = vi.fn();
const mockProjectsListDocumentEvents = vi.fn();
const mockProjectsListFailedDocumentSourceCleanups = vi.fn();
const mockProjectsRetryDocumentSourceCleanup = vi.fn();
const mockProjectsDeleteDocumentWithRetentionOverride = vi.fn();
const mockProjectsListRetentionApprovalRequests = vi.fn();
const mockProjectsCreateRetentionApprovalRequest = vi.fn();
const mockProjectsReviewRetentionApprovalRequest = vi.fn();
vi.mock('@/lib/api/projects', () => ({
  projectsApi: {
    list: (...args: unknown[]) => mockProjectsList(...args),
    get: (...args: unknown[]) => mockProjectsGet(...args),
    create: (...args: unknown[]) => mockProjectsCreate(...args),
    delete: (...args: unknown[]) => mockProjectsDelete(...args),
    listDomains: (...args: unknown[]) => mockProjectsListDomains(...args),
    addDomain: (...args: unknown[]) => mockProjectsAddDomain(...args),
    updateDomain: (...args: unknown[]) => mockProjectsUpdateDomain(...args),
    listCrawlRuns: (...args: unknown[]) => mockProjectsListCrawlRuns(...args),
    retryCrawlRun: (...args: unknown[]) => mockProjectsRetryCrawlRun(...args),
    listMembers: (...args: unknown[]) => mockProjectMembersList(...args),
    addMember: (...args: unknown[]) => mockProjectMembersAdd(...args),
    updateMember: (...args: unknown[]) => mockProjectMembersUpdate(...args),
    deleteMember: (...args: unknown[]) => mockProjectMembersDelete(...args),
    listDocuments: (...args: unknown[]) => mockProjectsListDocuments(...args),
    searchDocuments: (...args: unknown[]) => mockProjectsSearchDocuments(...args),
    reindexDocument: (...args: unknown[]) => mockProjectsReindexDocument(...args),
    listDocumentEvents: (...args: unknown[]) => mockProjectsListDocumentEvents(...args),
    listFailedDocumentSourceCleanups: (...args: unknown[]) => mockProjectsListFailedDocumentSourceCleanups(...args),
    retryDocumentSourceCleanup: (...args: unknown[]) => mockProjectsRetryDocumentSourceCleanup(...args),
    deleteDocumentWithRetentionOverride: (...args: unknown[]) => mockProjectsDeleteDocumentWithRetentionOverride(...args),
    listRetentionApprovalRequests: (...args: unknown[]) => mockProjectsListRetentionApprovalRequests(...args),
    createRetentionApprovalRequest: (...args: unknown[]) => mockProjectsCreateRetentionApprovalRequest(...args),
    reviewRetentionApprovalRequest: (...args: unknown[]) => mockProjectsReviewRetentionApprovalRequest(...args),
  },
}));

const mockStrategyRuns = vi.fn();
const mockStrategyList = vi.fn();
const mockStrategyCompareRuns = vi.fn();
const mockStrategyGenerate = vi.fn();
const mockStrategyEvents = vi.fn();
const mockStrategyAddComment = vi.fn();
const mockStrategyUpdateStatus = vi.fn();
const mockStrategyExportCsv = vi.fn();
vi.mock('@/lib/api/strategy', () => ({
  strategyApi: {
    runs: (...args: unknown[]) => mockStrategyRuns(...args),
    list: (...args: unknown[]) => mockStrategyList(...args),
    compareRuns: (...args: unknown[]) => mockStrategyCompareRuns(...args),
    generate: (...args: unknown[]) => mockStrategyGenerate(...args),
    events: (...args: unknown[]) => mockStrategyEvents(...args),
    addComment: (...args: unknown[]) => mockStrategyAddComment(...args),
    updateStatus: (...args: unknown[]) => mockStrategyUpdateStatus(...args),
    exportCsv: (...args: unknown[]) => mockStrategyExportCsv(...args),
    fullReport: vi.fn(),
  },
}));

const mockAdminGetOverview = vi.fn();
const mockAdminGetDeploymentPosture = vi.fn();
const mockAdminGetOrganizations = vi.fn();
const mockAdminGetProjects = vi.fn();
const mockAdminGetUsage = vi.fn();
const mockAdminGetAuditEvents = vi.fn();
const mockAdminGetProjectUsage = vi.fn();
const mockAdminGetProjectDocumentIntegrity = vi.fn();
const mockAdminDeleteProjectDocumentStorageOrphan = vi.fn();
const mockAdminCleanupProjectDocumentStorageTemporaryOrphans = vi.fn();
const mockAdminUpdateEntitlement = vi.fn();
const mockAdminUpdateProjectBillingOverride = vi.fn();
vi.mock('@/lib/api/admin', () => ({
  adminApi: {
    getOverview: (...args: unknown[]) => mockAdminGetOverview(...args),
    getDeploymentPosture: (...args: unknown[]) => mockAdminGetDeploymentPosture(...args),
    getOrganizations: (...args: unknown[]) => mockAdminGetOrganizations(...args),
    getProjects: (...args: unknown[]) => mockAdminGetProjects(...args),
    getUsage: (...args: unknown[]) => mockAdminGetUsage(...args),
    getAuditEvents: (...args: unknown[]) => mockAdminGetAuditEvents(...args),
    getProjectUsage: (...args: unknown[]) => mockAdminGetProjectUsage(...args),
    getProjectDocumentIntegrity: (...args: unknown[]) => mockAdminGetProjectDocumentIntegrity(...args),
    deleteProjectDocumentStorageOrphan: (...args: unknown[]) => mockAdminDeleteProjectDocumentStorageOrphan(...args),
    cleanupProjectDocumentStorageTemporaryOrphans: (...args: unknown[]) => mockAdminCleanupProjectDocumentStorageTemporaryOrphans(...args),
    updateEntitlement: (...args: unknown[]) => mockAdminUpdateEntitlement(...args),
    updateProjectBillingOverride: (...args: unknown[]) => mockAdminUpdateProjectBillingOverride(...args),
  },
}));

const mockBillingGetStatus = vi.fn();
const mockBillingCreateCheckout = vi.fn();
const mockBillingCreatePortal = vi.fn();
vi.mock('@/lib/api/billing', () => ({
  billingApi: {
    getStatus: (...args: unknown[]) => mockBillingGetStatus(...args),
    createCheckout: (...args: unknown[]) => mockBillingCreateCheckout(...args),
    createPortal: (...args: unknown[]) => mockBillingCreatePortal(...args),
  },
}));

const mockCrawlStatus = vi.fn();
const mockTasksList = vi.fn();
const mockTasksRetry = vi.fn();
const mockTasksReconcileStale = vi.fn();
vi.mock('@/lib/api/tasks', () => ({
  tasksApi: {
    getStatus: (...args: unknown[]) => mockCrawlStatus(...args),
    list: (...args: unknown[]) => mockTasksList(...args),
    retry: (...args: unknown[]) => mockTasksRetry(...args),
    reconcileStale: (...args: unknown[]) => mockTasksReconcileStale(...args),
  },
}));

const mockNotificationsList = vi.fn();
const mockNotificationsMarkRead = vi.fn();
const mockNotificationsMarkAllRead = vi.fn();
vi.mock('@/lib/api/notifications', () => ({
  notificationsApi: {
    list: (...args: unknown[]) => mockNotificationsList(...args),
    markRead: (...args: unknown[]) => mockNotificationsMarkRead(...args),
    markAllRead: (...args: unknown[]) => mockNotificationsMarkAllRead(...args),
  },
}));

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

function Wrapper({ children }: { children: React.ReactNode }) {
  const client = createQueryClient();
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

// ---------------------------------------------------------------------------
// Sidebar
// ---------------------------------------------------------------------------

import { Sidebar } from '@/components/layout/Sidebar';

describe('Sidebar', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  it('renders desktop navigation and mobile dashboard navigation without squeezing content', async () => {
    render(<Sidebar />);

    expect(screen.getByLabelText('Dashboard navigation')).toBeInTheDocument();
    expect(screen.getByText('Strategy')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Navigation' })).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: 'Account' })).not.toBeInTheDocument();

    await userEvent.click(screen.getAllByRole('button', { name: /toggle dark mode/i })[0]);

    expect(localStorage.getItem('csip-dark-mode')).toBe('true');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// NotificationBell
// ---------------------------------------------------------------------------

import { NotificationBell } from '@/components/layout/NotificationBell';

const MOCK_NOTIFICATION = {
  id: 'notif-1',
  org_id: 'org-1',
  project_id: 'proj-1',
  user_id: 'user-alice',
  actor_user_id: 'user-bob',
  notification_type: 'gap_mention',
  title: 'Mentioned in gap: Pricing',
  body: 'Bob mentioned you in the gap activity.',
  resource_type: 'gap',
  resource_id: 'gap-1',
  event_id: 'event-1',
  notification_metadata: { gap_id: 'gap-1' },
  read_at: null,
  created_at: '2026-06-04T12:00:00Z',
};

describe('NotificationBell', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockNotificationsList.mockResolvedValue({
      notifications: [MOCK_NOTIFICATION],
      total: 1,
      unread: 1,
    });
    mockNotificationsMarkRead.mockResolvedValue({ ...MOCK_NOTIFICATION, read_at: '2026-06-04T12:05:00Z' });
    mockNotificationsMarkAllRead.mockResolvedValue({ updated: 1 });
  });

  it('shows unread notifications and marks one read', async () => {
    render(<NotificationBell />, { wrapper: Wrapper });

    const bell = await screen.findByRole('button', { name: /notifications, 1 unread/i });
    await userEvent.click(bell);

    expect(await screen.findByText('Mentioned in gap: Pricing')).toBeInTheDocument();
    expect(screen.getByText('Bob mentioned you in the gap activity.').closest('a')).toHaveAttribute(
      'href',
      '/gaps?project_id=proj-1&gap_id=gap-1'
    );

    await userEvent.click(screen.getByRole('button', { name: /mark notification notif-1 read/i }));

    await waitFor(() => {
      expect(mockNotificationsMarkRead).toHaveBeenCalledWith('notif-1');
    });
  });

  it('marks all visible unread notifications read', async () => {
    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 1 unread/i }));
    await userEvent.click(screen.getByRole('button', { name: /mark all/i }));

    await waitFor(() => {
      expect(mockNotificationsMarkAllRead).toHaveBeenCalledWith();
    });
  });

  it('links gap notifications to the exact activity item when comment metadata is present', async () => {
    mockNotificationsList.mockResolvedValueOnce({
      notifications: [{
        ...MOCK_NOTIFICATION,
        id: 'notif-gap-comment-1',
        notification_metadata: {
          gap_id: 'gap-1',
          comment_id: 'comment/1?focus=true',
        },
      }],
      total: 1,
      unread: 1,
    });

    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 1 unread/i }));

    expect(await screen.findByText('Mentioned in gap: Pricing')).toBeInTheDocument();
    expect(screen.getByText('Bob mentioned you in the gap activity.').closest('a')).toHaveAttribute(
      'href',
      '/gaps?project_id=proj-1&gap_id=gap-1&comment_id=comment%2F1%3Ffocus%3Dtrue'
    );
  });

  it('pages through older unread notifications', async () => {
    const firstPage = Array.from({ length: 10 }, (_, index) => ({
      ...MOCK_NOTIFICATION,
      id: `notif-${index + 1}`,
      title: `Unread notification ${index + 1}`,
    }));
    const olderNotification = {
      ...MOCK_NOTIFICATION,
      id: 'notif-11',
      title: 'Older unread notification',
    };
    mockNotificationsList.mockImplementation(({ skip }: { skip?: number }) => Promise.resolve(
      skip === 10
        ? { notifications: [olderNotification], total: 11, unread: 11 }
        : { notifications: firstPage, total: 11, unread: 11 },
    ));

    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 11 unread/i }));
    expect(await screen.findByText('Showing 1-10 of 11 unread')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /older notifications/i }));

    expect(await screen.findByText('Older unread notification')).toBeInTheDocument();
    expect(screen.getByText('Showing 11-11 of 11 unread')).toBeInTheDocument();
    expect(mockNotificationsList).toHaveBeenCalledWith({ include_read: false, skip: 10, limit: 10 });
  });

  it('surfaces notification load failures and lets operators retry', async () => {
    mockNotificationsList
      .mockRejectedValueOnce(new ApiError('Server error. Please try again later.', 500))
      .mockResolvedValueOnce({
        notifications: [MOCK_NOTIFICATION],
        total: 1,
        unread: 1,
      });

    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /^notifications$/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load notifications');
    expect(screen.getByText('Server error. Please try again later.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));

    expect(await screen.findByText('Mentioned in gap: Pricing')).toBeInTheDocument();
    expect(mockNotificationsList).toHaveBeenCalledTimes(2);
  });

  it('links document notifications to the project workspace', async () => {
    mockNotificationsList.mockResolvedValueOnce({
      notifications: [{
        ...MOCK_NOTIFICATION,
        id: 'notif-doc-1',
        notification_type: 'document_retention_override',
        title: 'Retention override used',
        body: 'A protected document was deleted.',
        resource_type: 'document',
        resource_id: 'page-1',
        event_id: 'event-delete-1',
      }],
      total: 1,
      unread: 1,
    });
    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 1 unread/i }));

    expect(await screen.findByText('Retention override used')).toBeInTheDocument();
    expect(screen.getByText('A protected document was deleted.').closest('a')).toHaveAttribute('href', '/projects/proj-1');
  });

  it('links retention approval notifications to the project workspace', async () => {
    mockNotificationsList.mockResolvedValueOnce({
      notifications: [{
        ...MOCK_NOTIFICATION,
        id: 'notif-approval-1',
        notification_type: 'document_retention_approval_requested',
        title: 'Retention override approval requested',
        body: 'A protected document needs review.',
        resource_type: 'document_retention_approval',
        resource_id: 'approval-1',
        event_id: 'approval-1',
      }],
      total: 1,
      unread: 1,
    });
    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 1 unread/i }));

    expect(await screen.findByText('Retention override approval requested')).toBeInTheDocument();
    expect(screen.getByText('A protected document needs review.').closest('a')).toHaveAttribute('href', '/projects/proj-1');
  });

  it('links assigned-gap notifications to the exact project gap', async () => {
    mockNotificationsList.mockResolvedValueOnce({
      notifications: [{
        ...MOCK_NOTIFICATION,
        id: 'notif-gap-assigned-1',
        notification_type: 'gap_assigned',
        title: 'Gap assigned: Technical SEO',
        body: 'You were assigned to the gap.',
        resource_type: 'gap',
        resource_id: 'gap-resource-fallback',
        notification_metadata: { gap_id: 'gap/assigned?source=notification' },
      }],
      total: 1,
      unread: 1,
    });
    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 1 unread/i }));

    expect(await screen.findByText('Gap assigned: Technical SEO')).toBeInTheDocument();
    expect(screen.getByText('You were assigned to the gap.').closest('a')).toHaveAttribute(
      'href',
      '/gaps?project_id=proj-1&gap_id=gap%2Fassigned%3Fsource%3Dnotification'
    );
  });

  it('links strategy recommendation notifications to the exact report review thread', async () => {
    mockNotificationsList.mockResolvedValueOnce({
      notifications: [{
        ...MOCK_NOTIFICATION,
        id: 'notif-strategy-review-1',
        notification_type: 'strategy_recommendation_comment',
        title: 'Strategy recommendation note',
        body: 'A reviewer commented on a recommendation.',
        resource_type: 'strategy_recommendation',
        resource_id: 'rec-resource-fallback',
        notification_metadata: {
          recommendation_id: 'rec/2?view=activity',
          strategy_run_id: 'run/1',
        },
      }],
      total: 1,
      unread: 1,
    });
    render(<NotificationBell />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /notifications, 1 unread/i }));

    expect(await screen.findByText('Strategy recommendation note')).toBeInTheDocument();
    expect(screen.getByText('A reviewer commented on a recommendation.').closest('a')).toHaveAttribute(
      'href',
      '/reports?project_id=proj-1&strategy_run_id=run%2F1&recommendation_id=rec%2F2%3Fview%3Dactivity'
    );
  });
});

// ---------------------------------------------------------------------------
// ProjectMembersPanel
// ---------------------------------------------------------------------------

import { ProjectMembersPanel } from '@/components/projects/ProjectMembersPanel';

const MOCK_PROJECT_MEMBER = {
  id: 'member-1',
  project_id: 'proj-1',
  user_id: 'user-admin',
  email: 'admin@example.com',
  display_name: 'Admin User',
  role: 'admin' as const,
  created_by_user_id: 'owner',
  updated_by_user_id: 'owner',
  created_at: '2026-06-04T10:00:00Z',
  updated_at: '2026-06-04T10:00:00Z',
};

describe('ProjectMembersPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectMembersList.mockResolvedValue([MOCK_PROJECT_MEMBER]);
    mockProjectMembersAdd.mockResolvedValue({
      ...MOCK_PROJECT_MEMBER,
      id: 'member-2',
      user_id: 'user-editor',
      role: 'editor',
    });
    mockProjectMembersUpdate.mockResolvedValue({
      ...MOCK_PROJECT_MEMBER,
      display_name: 'Lead Admin',
      role: 'editor',
    });
    mockProjectMembersDelete.mockResolvedValue({});
  });

  it('adds project members with the selected role', async () => {
    mockProjectMembersList.mockResolvedValue([]);

    render(<ProjectMembersPanel projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('No project members yet.')).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/new member user id/i), 'user-editor');
    await userEvent.type(screen.getByLabelText(/new member display name/i), 'Editor User');
    await userEvent.type(screen.getByLabelText(/new member email/i), 'editor@example.com');
    await userEvent.selectOptions(screen.getByLabelText(/new member role/i), 'editor');
    await userEvent.click(screen.getByRole('button', { name: /add project member/i }));

    await waitFor(() => {
      expect(mockProjectMembersAdd).toHaveBeenCalledWith('proj-1', {
        user_id: 'user-editor',
        display_name: 'Editor User',
        email: 'editor@example.com',
        role: 'editor',
      });
    });
    expect(mockToastSuccess).toHaveBeenCalledWith('Project member added');
  });

  it('updates project member profile and role fields', async () => {
    render(<ProjectMembersPanel projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('user-admin')).toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText(/display name for user-admin/i));
    await userEvent.type(screen.getByLabelText(/display name for user-admin/i), 'Lead Admin');
    await userEvent.selectOptions(screen.getByLabelText(/role for user-admin/i), 'editor');
    await userEvent.click(screen.getByRole('button', { name: /save member user-admin/i }));

    await waitFor(() => {
      expect(mockProjectMembersUpdate).toHaveBeenCalledWith('proj-1', 'member-1', {
        display_name: 'Lead Admin',
        email: 'admin@example.com',
        role: 'editor',
      });
    });
    expect(mockToastSuccess).toHaveBeenCalledWith('Project member updated');
  });

  it('confirms project member removal and surfaces API errors', async () => {
    const confirmSpy = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    mockProjectMembersDelete.mockRejectedValueOnce(new Error('Project must keep at least one admin member'));

    render(<ProjectMembersPanel projectId="proj-1" />, { wrapper: Wrapper });

    const removeButton = await screen.findByRole('button', { name: /remove member user-admin/i });
    await userEvent.click(removeButton);
    expect(mockProjectMembersDelete).not.toHaveBeenCalled();

    await userEvent.click(removeButton);

    await waitFor(() => {
      expect(mockProjectMembersDelete).toHaveBeenCalledWith('proj-1', 'member-1');
      expect(mockToastError).toHaveBeenCalledWith(
        'Failed to remove project member: Project must keep at least one admin member'
      );
    });
    confirmSpy.mockRestore();
  });

  it('surfaces member roster load failures instead of an empty roster', async () => {
    mockProjectMembersList
      .mockRejectedValueOnce(new ApiError('Member roster unavailable', 503))
      .mockResolvedValueOnce([MOCK_PROJECT_MEMBER]);

    render(<ProjectMembersPanel projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load project members');
    expect(screen.getAllByText('Member roster unavailable').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Member roster unavailable', { selector: 'p.text-xs.text-gray-500' })).toBeInTheDocument();
    expect(screen.queryByText('No project members yet.')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /add project member/i })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry members/i }));

    expect(await screen.findByText('user-admin')).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// CoverageHeatmap
// ---------------------------------------------------------------------------

import { CoverageHeatmap } from '@/components/coverage/CoverageHeatmap';

const MOCK_TOPICS = [
  { id: 't1', name: 'Technical SEO', depth: 0, parent_id: null, coverage_score: 0.85, content_count: 12 },
  { id: 't2', name: 'Crawlability', depth: 1, parent_id: 't1', coverage_score: 0.45, content_count: 3 },
  { id: 't3', name: 'Content Marketing', depth: 0, parent_id: null, coverage_score: 0.15, content_count: 1 },
];

describe('CoverageHeatmap', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectMembersList.mockResolvedValue([]);
    mockGapsComments.mockResolvedValue({ comments: [], total: 0 });
  });

  it('renders topic names and coverage percentages when data is present', async () => {
    mockCoverageHeatmap.mockResolvedValue({ data: MOCK_TOPICS, total_topics: 3 });

    render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    // Wait for the topics to appear
    expect(await screen.findByText('Technical SEO')).toBeInTheDocument();
    expect(screen.getByText('Crawlability')).toBeInTheDocument();
    expect(screen.getByText('Content Marketing')).toBeInTheDocument();

    // Coverage percentages
    expect(screen.getByText('85%')).toBeInTheDocument();
    expect(screen.getByText('45%')).toBeInTheDocument();
    expect(screen.getByText('15%')).toBeInTheDocument();
  });

  it('renders the correct color classes based on coverage score', async () => {
    mockCoverageHeatmap.mockResolvedValue({ data: MOCK_TOPICS, total_topics: 3 });

    const { container } = render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Technical SEO');

    // 0.85 -> bg-green-500 (Excellent)
    const dots = container.querySelectorAll('.bg-green-500');
    expect(dots.length).toBeGreaterThanOrEqual(1);

    // 0.45 -> bg-yellow-400 (Fair)
    const yellowDots = container.querySelectorAll('.bg-yellow-400');
    expect(yellowDots.length).toBeGreaterThanOrEqual(1);

    // 0.15 -> bg-red-500 (Missing)
    const redDots = container.querySelectorAll('.bg-red-500');
    expect(redDots.length).toBeGreaterThanOrEqual(1);
  });

  it('shows empty state when there are no topics', async () => {
    mockCoverageHeatmap.mockResolvedValue({ data: [], total_topics: 0 });

    render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('No topics analyzed yet')).toBeInTheDocument();
  });

  it('surfaces heatmap load failures instead of the no-topic setup state', async () => {
    mockCoverageHeatmap.mockRejectedValueOnce(new ApiError('Coverage database unavailable', 503));

    render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load coverage heatmap');
    expect(screen.getByText('Coverage database unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No topics analyzed yet')).not.toBeInTheDocument();
  });

  it('renders the legend with all five levels', async () => {
    mockCoverageHeatmap.mockResolvedValue({ data: MOCK_TOPICS, total_topics: 3 });

    render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Technical SEO');

    expect(screen.getByText('Excellent')).toBeInTheDocument();
    expect(screen.getByText('Good')).toBeInTheDocument();
    expect(screen.getByText('Fair')).toBeInTheDocument();
    expect(screen.getByText('Weak')).toBeInTheDocument();
    expect(screen.getByText('Missing')).toBeInTheDocument();
  });

  it('shows content count for root topics', async () => {
    mockCoverageHeatmap.mockResolvedValue({ data: MOCK_TOPICS, total_topics: 3 });

    render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Technical SEO');

    expect(screen.getByText('12 passages')).toBeInTheDocument();
    expect(screen.getByText('1 passage')).toBeInTheDocument();
  });

  it('calls coverageApi.analyze when the Analyze button is clicked', async () => {
    mockCoverageHeatmap.mockResolvedValue({ data: MOCK_TOPICS, total_topics: 3 });
    mockCoverageAnalyze.mockResolvedValue({ topics_analyzed: 3, results: [] });

    render(<CoverageHeatmap projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Technical SEO');

    const analyzeBtn = screen.getByRole('button', { name: /analyze/i });
    await userEvent.click(analyzeBtn);

    expect(mockCoverageAnalyze).toHaveBeenCalledWith('proj-1');
  });
});

// ---------------------------------------------------------------------------
// GapBacklog
// ---------------------------------------------------------------------------

import { GapBacklog } from '@/components/gaps/GapBacklog';

const MOCK_GAPS = [
  {
    id: 'g1',
    topic: 'link building strategies',
    gap_type: 'missing_topic',
    severity: 0.8,
    seo_opportunity: 500,
    priority_score: 0.72,
    status: 'open',
    evidence: {},
    sample_queries: ['How to build backlinks?', 'Best link building tools'],
    frequency: 14,
    suggested_doc_title: 'Complete Guide to Link Building',
    created_at: null,
    updated_at: null,
  },
  {
    id: 'g2',
    topic: 'keyword research basics',
    gap_type: 'thin_coverage',
    severity: 0.5,
    seo_opportunity: 300,
    priority_score: 0.45,
    status: 'acknowledged',
    evidence: {},
    sample_queries: ['How to do keyword research?'],
    frequency: 8,
    suggested_doc_title: null,
    created_at: '2026-04-01T10:00:00Z',
    updated_at: null,
  },
];

describe('GapBacklog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectMembersList.mockResolvedValue([]);
    mockGapsComments.mockResolvedValue({ comments: [], total: 0 });
  });

  it('renders a list of gaps with topic names', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('link building strategies')).toBeInTheDocument();
    expect(screen.getByText('keyword research basics')).toBeInTheDocument();
  });

  it('opens a linked gap activity view from notification query state', async () => {
    mockGapsList.mockResolvedValue({ gaps: [MOCK_GAPS[1]], total: 1 });
    mockGapsComments.mockResolvedValue({
      comments: [
        {
          id: 'comment-linked',
          gap_id: 'g2',
          author_user_id: 'user-alice',
          body: 'Please review the next draft.',
          event_type: 'comment',
          event_metadata: {},
          mentioned_user_ids: [],
          mentions: [],
          unresolved_mentions: [],
          ambiguous_mentions: [],
          created_at: '2026-06-04T12:00:00Z',
        },
      ],
      total: 1,
    });

    render(<GapBacklog projectId="proj-1" initialGapId="g2" initialCommentId="comment-linked" />, { wrapper: Wrapper });

    expect(await screen.findByText('keyword research basics')).toBeInTheDocument();
    expect(screen.getByText('Showing one gap')).toBeInTheDocument();
    await waitFor(() => {
      expect(mockGapsList).toHaveBeenCalledWith(
        'proj-1',
        expect.objectContaining({
          gapId: 'g2',
          skip: 0,
          limit: 50,
        })
      );
    });
    expect(await screen.findByText('Team Activity')).toBeInTheDocument();
    expect(screen.getByText('Showing linked activity comment-linked')).toBeInTheDocument();
    expect(screen.getByText('Please review the next draft.')).toBeInTheDocument();
    await waitFor(() => {
      expect(mockGapsComments).toHaveBeenCalledWith('proj-1', 'g2', 0, 50, 'comment-linked');
    });

    await userEvent.click(screen.getByRole('button', { name: /show all activity/i }));
    await waitFor(() => {
      expect(mockGapsComments).toHaveBeenLastCalledWith('proj-1', 'g2', 0, 50, null);
    });

    await userEvent.click(screen.getByRole('button', { name: /show all gaps/i }));

    await waitFor(() => {
      expect(mockGapsList).toHaveBeenLastCalledWith(
        'proj-1',
        expect.not.objectContaining({ gapId: 'g2' })
      );
    });
  });

  it('renders status badges for each gap', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('link building strategies');

    // Status text appears inside badge spans
    expect(screen.getByText('open')).toBeInTheDocument();
    expect(screen.getByText('acknowledged')).toBeInTheDocument();
  });

  it('shows Acknowledge button for open gaps', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    const ackBtn = within(gapCard).getByRole('button', { name: /acknowledge/i });
    expect(ackBtn).toBeInTheDocument();
  });

  it('shows Resolve button for acknowledged gaps', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('keyword research basics')).closest('.p-4') as HTMLElement;
    const resolveBtn = within(gapCard).getByRole('button', { name: /resolve/i });
    expect(resolveBtn).toBeInTheDocument();
  });

  it('calls gapsApi.acknowledge when Acknowledge is clicked', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockGapsAcknowledge.mockResolvedValue({});

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    const ackBtn = within(gapCard).getByRole('button', { name: /acknowledge/i });
    await userEvent.click(ackBtn);

    expect(mockGapsAcknowledge).toHaveBeenCalledWith('proj-1', 'g1');
  });

  it('calls gapsApi.resolve when Resolve is clicked', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockGapsResolve.mockResolvedValue({});

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('keyword research basics')).closest('.p-4') as HTMLElement;
    const resolveBtn = within(gapCard).getByRole('button', { name: /resolve/i });
    await userEvent.click(resolveBtn);

    expect(mockGapsResolve).toHaveBeenCalledWith('proj-1', 'g2');
  });

  it('renders sample queries when present', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('link building strategies');

    // Sample queries are rendered with smart quotes around them
    expect(screen.getByText(/How to build backlinks/)).toBeInTheDocument();
    expect(screen.getByText(/Best link building tools/)).toBeInTheDocument();
  });

  it('renders suggested doc title when present', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('link building strategies');

    expect(screen.getByText('Complete Guide to Link Building')).toBeInTheDocument();
  });

  it('shows empty state when no gaps match the filter', async () => {
    mockGapsList.mockResolvedValue({ gaps: [], total: 0 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('No gaps detected')).toBeInTheDocument();
  });

  it('surfaces gap backlog load failures and lets operators retry', async () => {
    mockGapsList
      .mockRejectedValueOnce(new ApiError('Server error. Please try again later.', 500))
      .mockResolvedValueOnce({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load knowledge gaps');
    expect(screen.getByText('Server error. Please try again later.')).toBeInTheDocument();
    expect(screen.queryByText('No gaps detected')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));

    expect(await screen.findByText('link building strategies')).toBeInTheDocument();
    expect(screen.getByText('keyword research basics')).toBeInTheDocument();
    expect(mockGapsList).toHaveBeenCalledTimes(2);
  });

  it('surfaces project member roster failures for gap assignment and mentions', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList
      .mockRejectedValueOnce(new ApiError('Project member roster unavailable', 503))
      .mockResolvedValueOnce([
        {
          id: 'member-1',
          project_id: 'proj-1',
          user_id: 'user-alice',
          email: 'alice@example.com',
          display_name: 'Alice Manager',
          role: 'editor',
          created_by_user_id: 'admin',
          updated_by_user_id: 'admin',
          created_at: null,
          updated_at: null,
        },
      ]);

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load project members');
    expect(screen.getByText('Project member roster unavailable')).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Alice Manager' })).not.toBeInTheDocument();

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));
    expect(within(gapCard).getByText('Assignment unavailable until project members load.')).toBeInTheDocument();
    expect(within(gapCard).getByRole('button', { name: /assign/i })).toBeDisabled();
    expect(within(gapCard).queryByLabelText(/assign owner/i)).not.toBeInTheDocument();
    expect(within(gapCard).queryByRole('button', { name: /mention alice manager/i })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry members/i }));

    expect(await screen.findByRole('option', { name: 'Alice Manager' })).toBeInTheDocument();
  });

  it('keeps manual assignment available when a project has no roster', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([]);

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    expect(within(gapCard).getByPlaceholderText('User ID (no project roster)')).toBeInTheDocument();
    expect(within(gapCard).getByRole('button', { name: /assign/i })).toBeEnabled();
  });

  it('renders filter buttons', async () => {
    mockGapsList.mockResolvedValue({ gaps: [], total: 0 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('No gaps detected');

    expect(screen.getByRole('button', { name: 'Open' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Acknowledged' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Resolved' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'All' })).toBeInTheDocument();
  });

  it('filters gaps by assignee ownership', async () => {
    mockGapsList.mockResolvedValue({ gaps: [], total: 0 });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const ownership = await screen.findByLabelText('Filter gaps by assignee');
    expect(await screen.findByRole('option', { name: 'Alice Manager' })).toBeInTheDocument();

    await userEvent.selectOptions(ownership, '__unassigned__');
    await waitFor(() => {
      expect(mockGapsList).toHaveBeenLastCalledWith(
        'proj-1',
        expect.objectContaining({
          status: 'open',
          unassigned: true,
        })
      );
    });

    await userEvent.selectOptions(ownership, 'user:user-alice');
    await waitFor(() => {
      expect(mockGapsList).toHaveBeenLastCalledWith(
        'proj-1',
        expect.objectContaining({
          status: 'open',
          assignedToUserId: 'user-alice',
          unassigned: false,
        })
      );
    });
  });

  it('pages through older gap backlog items', async () => {
    const olderGap = {
      ...MOCK_GAPS[0],
      id: 'g-older',
      topic: 'enterprise taxonomy operations',
      frequency: 3,
    };
    mockGapsList.mockImplementation((_projectId, filters) => {
      if ((filters as { skip?: number } | undefined)?.skip === 50) {
        return Promise.resolve({ gaps: [olderGap], total: 75 });
      }
      return Promise.resolve({ gaps: [MOCK_GAPS[0]], total: 75 });
    });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('link building strategies')).toBeInTheDocument();
    expect(screen.getByText('Showing 1-1 of 75 gaps')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /older/i }));

    expect(await screen.findByText('enterprise taxonomy operations')).toBeInTheDocument();
    expect(screen.getByText('Showing 51-51 of 75 gaps')).toBeInTheDocument();
    expect(mockGapsList).toHaveBeenLastCalledWith(
      'proj-1',
      expect.objectContaining({
        status: 'open',
        skip: 50,
        limit: 50,
      })
    );
  });

  it('shows frequency count for each gap', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('link building strategies');

    expect(screen.getByText('14x asked')).toBeInTheDocument();
    expect(screen.getByText('8x asked')).toBeInTheDocument();
  });

  it('surfaces owner and last activity triage metadata on gap cards', async () => {
    mockGapsList.mockResolvedValue({
      gaps: [
        {
          ...MOCK_GAPS[0],
          assigned_to_user_id: 'user-alice',
          last_activity_at: '2026-06-04T12:00:00Z',
        },
        {
          ...MOCK_GAPS[1],
          assigned_to_user_id: null,
          last_activity_at: null,
        },
      ],
      total: 2,
    });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('link building strategies');
    expect(screen.getByText('Owner: Alice Manager')).toBeInTheDocument();
    expect(screen.getByText('Owner: Unassigned')).toBeInTheDocument();
    expect(screen.getByText(/Last activity/)).toBeInTheDocument();
  });

  it('assigns gaps from the project member roster', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);
    mockGapsUpdate.mockResolvedValue({});

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));
    await userEvent.selectOptions(within(gapCard).getByLabelText(/assign owner/i), 'user-alice');
    await userEvent.click(within(gapCard).getByRole('button', { name: /assign/i }));

    expect(mockGapsUpdate).toHaveBeenCalledWith(
      'proj-1',
      'g1',
      expect.objectContaining({ assigned_to_user_id: 'user-alice' })
    );
  });

  it('hides read-only project viewers from gap assignment choices', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-viewer',
        project_id: 'proj-1',
        user_id: 'user-viewer',
        email: 'viewer@example.com',
        display_name: 'Read Only',
        role: 'viewer',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
      {
        id: 'member-editor',
        project_id: 'proj-1',
        user_id: 'user-editor',
        email: 'editor@example.com',
        display_name: 'Editor Owner',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    const ownerSelect = within(gapCard).getByLabelText(/assign owner/i);
    expect(within(ownerSelect).queryByRole('option', { name: /Read Only/ })).not.toBeInTheDocument();
    expect(within(ownerSelect).getByRole('option', { name: /Editor Owner/ })).toBeInTheDocument();
  });

  it('blocks resubmitting a legacy viewer gap owner until reassigned or unassigned', async () => {
    mockGapsList.mockResolvedValue({
      gaps: [{ ...MOCK_GAPS[0], assigned_to_user_id: 'user-viewer' }],
      total: 1,
    });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-viewer',
        project_id: 'proj-1',
        user_id: 'user-viewer',
        email: 'viewer@example.com',
        display_name: 'Read Only',
        role: 'viewer',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
      {
        id: 'member-editor',
        project_id: 'proj-1',
        user_id: 'user-editor',
        email: 'editor@example.com',
        display_name: 'Editor Owner',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));
    expect(within(gapCard).getByText('Owner: Read Only')).toBeInTheDocument();
    expect(within(gapCard).getByRole('button', { name: /assign/i })).toBeDisabled();

    await userEvent.selectOptions(within(gapCard).getByLabelText(/assign owner/i), 'user-editor');
    await userEvent.click(within(gapCard).getByRole('button', { name: /assign/i }));

    expect(mockGapsUpdate).toHaveBeenCalledWith(
      'proj-1',
      'g1',
      expect.objectContaining({ assigned_to_user_id: 'user-editor' })
    );
  });

  it('inserts roster mentions and renders resolved mention activity', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);
    mockGapsComments.mockResolvedValue({
      comments: [
        {
          id: 'comment-1',
          gap_id: 'g1',
          author_user_id: 'user-bob',
          body: 'Please review this.',
          event_type: 'comment',
          event_metadata: {},
          mentioned_user_ids: ['user-alice'],
          mentions: [
            {
              token: 'alice-manager',
              user_id: 'user-alice',
              email: 'alice@example.com',
              display_name: 'Alice Manager',
              role: 'editor',
            },
          ],
          unresolved_mentions: [],
          created_at: '2026-06-04T12:00:00Z',
        },
      ],
      total: 1,
    });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    expect(await within(gapCard).findByText('Please review this.')).toBeInTheDocument();
    expect(within(gapCard).getAllByText('Alice Manager').length).toBeGreaterThanOrEqual(1);

    await userEvent.click(within(gapCard).getByRole('button', { name: /mention alice manager as @alice-manager/i }));
    expect(within(gapCard).getByLabelText(/add team note/i)).toHaveValue('@alice-manager ');
  });

  it('renders ambiguous mention activity for review', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([]);
    mockGapsComments.mockResolvedValue({
      comments: [
        {
          id: 'comment-ambiguous',
          gap_id: 'g1',
          author_user_id: 'user-bob',
          body: 'Can @alice-smith review this?',
          event_type: 'comment',
          event_metadata: {},
          mentioned_user_ids: [],
          mentions: [],
          unresolved_mentions: [],
          ambiguous_mentions: [
            {
              token: 'alice-smith',
              candidates: [
                {
                  user_id: 'user-alice-1',
                  email: 'alice.one@example.com',
                  display_name: 'Alice Smith',
                  role: 'editor',
                },
                {
                  user_id: 'user-alice-2',
                  email: 'alice.two@example.com',
                  display_name: 'Alice Smith',
                  role: 'editor',
                },
              ],
            },
          ],
          created_at: '2026-06-04T12:00:00Z',
        },
      ],
      total: 1,
    });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    expect(await within(gapCard).findByText('Can @alice-smith review this?')).toBeInTheDocument();
    expect(within(gapCard).getByText('Ambiguous: @alice-smith (2 matches)')).toBeInTheDocument();
  });

  it('trims gap collaboration comments before submitting them', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockGapsAddComment.mockResolvedValue({
      id: 'comment-created',
      gap_id: 'g1',
      author_user_id: 'user-bob',
      body: 'Please review @alice-manager',
      event_type: 'comment',
      event_metadata: {},
      mentioned_user_ids: [],
      mentions: [],
      unresolved_mentions: [],
      created_at: '2026-06-04T12:00:00Z',
    });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));
    await userEvent.type(
      within(gapCard).getByLabelText(/add team note/i),
      '  Please review @alice-manager  '
    );
    await userEvent.click(within(gapCard).getByRole('button', { name: /submit team note/i }));

    await waitFor(() => {
      expect(mockGapsAddComment).toHaveBeenCalledWith(
        'proj-1',
        'g1',
        'Please review @alice-manager'
      );
    });
  });

  it('surfaces gap activity load failures instead of no activity', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockGapsComments
      .mockRejectedValueOnce(new ApiError('Gap activity unavailable', 503))
      .mockResolvedValueOnce({
        comments: [
          {
            id: 'comment-latest',
            gap_id: 'g1',
            author_user_id: 'user-bob',
            body: 'Latest team note.',
            event_type: 'comment',
            event_metadata: {},
            mentioned_user_ids: [],
            mentions: [],
            unresolved_mentions: [],
            created_at: '2026-06-04T12:00:00Z',
          },
        ],
        total: 1,
      });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    expect(await within(gapCard).findByRole('alert')).toHaveTextContent('Unable to load gap activity');
    expect(within(gapCard).getByText('Gap activity unavailable')).toBeInTheDocument();
    expect(within(gapCard).queryByText('No activity yet.')).not.toBeInTheDocument();

    await userEvent.click(within(gapCard).getByRole('button', { name: /retry activity/i }));

    expect(await within(gapCard).findByText('Latest team note.')).toBeInTheDocument();
  });

  it('pages through older gap activity comments', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([]);
    mockGapsComments
      .mockResolvedValueOnce({
        comments: [
          {
            id: 'comment-latest',
            gap_id: 'g1',
            author_user_id: 'user-bob',
            body: 'Latest team note.',
            event_type: 'comment',
            event_metadata: {},
            mentioned_user_ids: [],
            mentions: [],
            unresolved_mentions: [],
            created_at: '2026-06-04T12:00:00Z',
          },
        ],
        total: 75,
      })
      .mockResolvedValueOnce({
        comments: [
          {
            id: 'comment-older',
            gap_id: 'g1',
            author_user_id: 'user-bob',
            body: 'Older team note.',
            event_type: 'comment',
            event_metadata: {},
            mentioned_user_ids: [],
            mentions: [],
            unresolved_mentions: [],
            created_at: '2026-06-03T12:00:00Z',
          },
        ],
        total: 75,
      });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    expect(await within(gapCard).findByText('Showing 1-1 of 75 activity items')).toBeInTheDocument();
    await userEvent.click(within(gapCard).getByRole('button', { name: /older/i }));

    await waitFor(() => {
      expect(mockGapsComments).toHaveBeenLastCalledWith('proj-1', 'g1', 50, 50, null);
    });
  });

  it('renders readable gap audit changes with project member names', async () => {
    mockGapsList.mockResolvedValue({ gaps: MOCK_GAPS, total: 2 });
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
      {
        id: 'member-2',
        project_id: 'proj-1',
        user_id: 'user-bob',
        email: 'bob@example.com',
        display_name: 'Bob Editor',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);
    mockGapsComments.mockResolvedValue({
      comments: [
        {
          id: 'audit-1',
          gap_id: 'g1',
          author_user_id: 'user-bob',
          body: 'Gap updated',
          event_type: 'update',
          event_metadata: {
            changes: {
              assigned_to_user_id: { from: null, to: 'user-alice' },
              severity: { from: 0.5, to: 0.8 },
            },
          },
          mentioned_user_ids: [],
          mentions: [],
          unresolved_mentions: [],
          created_at: '2026-06-04T12:00:00Z',
        },
      ],
      total: 1,
    });

    render(<GapBacklog projectId="proj-1" />, { wrapper: Wrapper });

    const gapCard = (await screen.findByText('link building strategies')).closest('.p-4') as HTMLElement;
    await userEvent.click(within(gapCard).getByRole('button', { name: /activity/i }));

    await waitFor(() => {
      expect(within(gapCard).getAllByText('Bob Editor').length).toBeGreaterThanOrEqual(1);
    });
    expect(within(gapCard).getByText(/Assignment Unassigned -> Alice Manager/)).toBeInTheDocument();
    expect(within(gapCard).getByText(/Severity 0.5 -> 0.8/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// DocumentInventory
// ---------------------------------------------------------------------------

import { DocumentInventory } from '@/components/documents/DocumentInventory';

const MOCK_DOCUMENT = {
  page_id: 'page-1',
  domain_id: 'domain-1',
  domain_url: 'https://example.com',
  url: 'source.txt',
  title: 'Implementation Plan',
  word_count: 250,
  source_type: 'upload',
  source_label: 'source.txt',
  source_trust_label: 'uploaded_doc',
  retention_policy: 'standard',
  retention_expires_at: null,
  legal_hold: false,
  created_by_user_id: 'user-alice',
  updated_by_user_id: 'user-alice',
  rag_added_at: '2026-06-04T12:00:00Z',
  ingest_job_id: 'ingest-1',
  document_source_id: 'source-current',
  source_filename: 'source.txt',
  source_content_type: 'text/plain',
  source_byte_size: 1024,
  source_sha256: 'abcdef1234567890',
  source_storage_backend: 's3',
  source_created_by_user_id: 'user-alice',
  source_created_at: '2026-06-04T11:55:00Z',
  source_updated_by_user_id: 'user-alice',
  source_updated_at: '2026-06-04T11:55:00Z',
  source_extraction_status: 'completed',
  source_extraction_method: 'text_decode:utf-8',
  source_extraction_error: null,
  chunk_count: 3,
  last_indexed_at: '2026-06-04T12:00:00Z',
  sitemap_url: null,
  sitemap_lastmod: null,
  sitemap_changefreq: null,
  sitemap_priority: null,
  crawled_at: '2026-06-04T12:00:00Z',
  published_at: null,
};

describe('DocumentInventory', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);
    mockProjectsListDocuments.mockResolvedValue({ documents: [MOCK_DOCUMENT], total: 1 });
    mockProjectsSearchDocuments.mockResolvedValue({
      query: 'implementation plan',
      context: '',
      sources: [],
      result_count: 0,
    });
    mockProjectsListFailedDocumentSourceCleanups.mockResolvedValue({ events: [], total: 0 });
    mockProjectsListRetentionApprovalRequests.mockResolvedValue({ approvals: [], total: 0 });
    mockProjectsListDocumentEvents.mockResolvedValue({
      events: [
        {
          id: 'event-failed-1',
          project_id: 'proj-1',
          page_id: 'page-1',
          document_source_id: 'source-old',
          retry_of_document_event_id: null,
          actor_user_id: 'user-alice',
          event_type: 'source_storage_delete_failed',
          event_metadata: {
            filename: 'source.txt',
            storage_backend: 's3',
            storage_key: 'old-key',
            error: 'Object store unavailable',
          },
          created_at: '2026-06-04T12:05:00Z',
        },
      ],
      total: 1,
    });
    mockProjectsRetryDocumentSourceCleanup.mockResolvedValue({
      status: 'retried',
      source_storage_deleted: true,
      retry_of_document_event_id: 'event-failed-1',
      event: {
        id: 'event-success-1',
        project_id: 'proj-1',
        page_id: 'page-1',
        document_source_id: 'source-old',
        retry_of_document_event_id: 'event-failed-1',
        actor_user_id: 'user-alice',
        event_type: 'source_storage_delete',
        event_metadata: {},
        created_at: '2026-06-04T12:06:00Z',
      },
    });
    mockProjectsDeleteDocumentWithRetentionOverride.mockResolvedValue({
      page_id: 'page-1',
      deleted: true,
      deleted_chunks: 3,
      document_source_deleted: true,
      source_storage_deleted: true,
      retention_override: true,
      retention_block_reason: 'Document retention policy is permanent',
      deleted_by_user_id: 'admin',
    });
    mockProjectsCreateRetentionApprovalRequest.mockResolvedValue({
      id: 'approval-1',
      project_id: 'proj-1',
      page_id: 'page-1',
      document_source_id: 'source-current',
      status: 'pending',
      requested_by_user_id: 'user-alice',
      reviewed_by_user_id: null,
      consumed_by_user_id: null,
      request_reason: 'Approved by legal',
      review_note: null,
      approval_reference: 'LEGAL-42',
      retention_block_reason: 'Document retention policy is permanent',
      document_title: 'Implementation Plan',
      document_url: 'source.txt',
      request_metadata: {},
      created_at: '2026-06-04T12:00:00Z',
      updated_at: '2026-06-04T12:00:00Z',
      reviewed_at: null,
      consumed_at: null,
    });
    mockProjectsReviewRetentionApprovalRequest.mockResolvedValue({
      id: 'approval-1',
      project_id: 'proj-1',
      page_id: 'page-1',
      document_source_id: 'source-current',
      status: 'approved',
      requested_by_user_id: 'user-alice',
      reviewed_by_user_id: 'admin',
      consumed_by_user_id: null,
      request_reason: 'Approved by legal',
      review_note: 'Looks valid',
      approval_reference: 'LEGAL-42',
      retention_block_reason: 'Document retention policy is permanent',
      document_title: 'Implementation Plan',
      document_url: 'source.txt',
      request_metadata: {},
      created_at: '2026-06-04T12:00:00Z',
      updated_at: '2026-06-04T12:05:00Z',
      reviewed_at: '2026-06-04T12:05:00Z',
      consumed_at: null,
    });
  });

  it('surfaces document inventory load failures and lets operators retry', async () => {
    mockProjectsListDocuments
      .mockRejectedValueOnce(new ApiError('Server error. Please try again later.', 500))
      .mockResolvedValueOnce({ documents: [MOCK_DOCUMENT], total: 1 });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load knowledge base documents');
    expect(screen.getByText('Server error. Please try again later.')).toBeInTheDocument();
    expect(screen.queryByText('No documents indexed yet')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));

    expect(await screen.findByText('Implementation Plan')).toBeInTheDocument();
    expect(mockProjectsListDocuments).toHaveBeenCalledTimes(2);
  });

  it('surfaces contributor lookup failures without hiding raw RAG provenance', async () => {
    mockProjectMembersList
      .mockRejectedValueOnce(new ApiError('Project member service unavailable', 503))
      .mockResolvedValueOnce([
        {
          id: 'member-1',
          project_id: 'proj-1',
          user_id: 'user-alice',
          email: 'alice@example.com',
          display_name: 'Alice Manager',
          role: 'editor',
          created_by_user_id: 'admin',
          updated_by_user_id: 'admin',
          created_at: null,
          updated_at: null,
        },
      ]);

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Unable to resolve document contributors')).toBeInTheDocument();
    expect(screen.getByText('Project member service unavailable')).toBeInTheDocument();
    expect(await screen.findByText('RAG by user-alice')).toBeInTheDocument();
    expect(screen.getByText(/Source supplied by user-alice/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry contributors/i }));

    expect(await screen.findByText('RAG by Alice Manager')).toBeInTheDocument();
    expect(screen.getByText(/Source supplied by Alice Manager/)).toBeInTheDocument();
  });

  it('searches RAG citations and renders retrieved source provenance', async () => {
    mockProjectsSearchDocuments.mockResolvedValue({
      query: 'implementation plan',
      context: 'Implementation Plan context',
      result_count: 1,
      sources: [
        {
          url: 'https://example.com/evidence',
          heading_path: 'Implementation Plan > Evidence',
          score: 0.91,
          page_id: 'page-citation-1',
          source_type: 'upload',
          source_label: 'Architecture Evidence',
          source_trust_label: 'uploaded_doc',
          created_by_user_id: 'user-alice',
          updated_by_user_id: 'user-alice',
          ingest_job_id: 'ingest-citation-1',
          document_source_id: 'source-citation-99',
          source_sha256: 'abcdef1234567890',
          source_storage_backend: 's3',
          source_created_by_user_id: 'user-alice',
          source_created_at: '2026-06-04T11:55:00Z',
          source_updated_by_user_id: 'user-alice',
          source_updated_at: '2026-06-04T11:55:00Z',
          source_extraction_status: 'completed',
          source_extraction_method: 'text_decode:utf-8',
        },
      ],
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.type(screen.getByLabelText('Search RAG citations'), 'implementation plan');
    await userEvent.click(screen.getByRole('button', { name: /run rag citation search/i }));

    await waitFor(() => {
      expect(mockProjectsSearchDocuments).toHaveBeenCalledWith('proj-1', 'implementation plan', 5);
    });
    expect(await screen.findByText('Retrieved Citations')).toBeInTheDocument();
    expect(screen.getByText('Architecture Evidence')).toBeInTheDocument();
    expect(screen.getByText('Page page-citation-1')).toBeInTheDocument();
    expect(screen.getByText('Retained source source-citation-99')).toBeInTheDocument();
    expect(screen.getByText('stored in s3 - sha256:abcdef1234')).toBeInTheDocument();
    expect(screen.getAllByText('RAG by Alice Manager').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Source supplied by Alice Manager/).length).toBeGreaterThan(0);
    expect(screen.getByText('Extraction completed via text_decode:utf-8')).toBeInTheDocument();
  });

  it('shows the latest retained-source supplier separately from the original supplier', async () => {
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
      {
        id: 'member-2',
        project_id: 'proj-1',
        user_id: 'user-bob',
        email: 'bob@example.com',
        display_name: 'Bob Editor',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);
    mockProjectsListDocuments.mockResolvedValue({
      documents: [
        {
          ...MOCK_DOCUMENT,
          updated_by_user_id: 'user-bob',
          source_updated_by_user_id: 'user-bob',
          source_updated_at: '2026-06-05T09:30:00Z',
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText(/Source supplied by Alice Manager/)).toBeInTheDocument();
    expect(screen.getByText(/Source refreshed by Bob Editor/)).toBeInTheDocument();
  });

  it('shows source supplier provenance inside document activity events', async () => {
    mockProjectMembersList.mockResolvedValue([
      {
        id: 'member-1',
        project_id: 'proj-1',
        user_id: 'user-alice',
        email: 'alice@example.com',
        display_name: 'Alice Manager',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
      {
        id: 'member-2',
        project_id: 'proj-1',
        user_id: 'user-bob',
        email: 'bob@example.com',
        display_name: 'Bob Editor',
        role: 'editor',
        created_by_user_id: 'admin',
        updated_by_user_id: 'admin',
        created_at: null,
        updated_at: null,
      },
    ]);
    mockProjectsListDocumentEvents.mockResolvedValue({
      events: [
        {
          id: 'event-upload-refresh',
          project_id: 'proj-1',
          page_id: 'page-1',
          document_source_id: 'source-current',
          retry_of_document_event_id: null,
          actor_user_id: 'user-bob',
          event_type: 'upload',
          event_metadata: {
            operation: 'updated',
            filename: 'source.txt',
            chunks: 3,
            source_created_by_user_id: 'user-alice',
            source_created_at: '2026-06-04T11:55:00Z',
            source_updated_by_user_id: 'user-bob',
            source_updated_at: '2026-06-05T09:30:00Z',
          },
          created_at: '2026-06-05T09:30:00Z',
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.click(screen.getByRole('button', { name: /show activity/i }));

    expect(await screen.findByText('Upload')).toBeInTheDocument();
    expect(screen.getByText('Updated - source.txt - 3 chunks')).toBeInTheDocument();
    expect(screen.getAllByText(/Source supplied by Alice Manager/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Source refreshed by Bob Editor/)).toBeInTheDocument();
    expect(screen.getAllByText(/Bob Editor - .*2026/).length).toBeGreaterThan(0);
  });

  it('surfaces retention approval load failures instead of hiding the review queue', async () => {
    mockProjectsListRetentionApprovalRequests
      .mockRejectedValueOnce(new ApiError('Retention approvals unavailable', 503))
      .mockResolvedValueOnce({
        approvals: [
          {
            id: 'approval-1',
            project_id: 'proj-1',
            page_id: 'page-1',
            document_source_id: 'source-current',
            status: 'pending',
            requested_by_user_id: 'user-alice',
            reviewed_by_user_id: null,
            consumed_by_user_id: null,
            request_reason: 'Approved by legal',
            review_note: null,
            approval_reference: 'LEGAL-42',
            retention_block_reason: 'Document retention policy is permanent',
            document_title: 'Implementation Plan',
            document_url: 'source.txt',
            request_metadata: {},
            created_at: '2026-06-04T12:00:00Z',
            updated_at: '2026-06-04T12:00:00Z',
            reviewed_at: null,
            consumed_at: null,
          },
        ],
        total: 1,
      });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Unable to load retention approvals')).toBeInTheDocument();
    expect(screen.getByText('Retention approvals unavailable')).toBeInTheDocument();
    expect(screen.queryByText('Retention Approvals')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry approvals/i }));

    expect(await screen.findByText('Retention Approvals')).toBeInTheDocument();
    expect(screen.getByText('LEGAL-42', { exact: false })).toBeInTheDocument();
  });

  it('surfaces source cleanup backlog load failures instead of hiding failed retained-source cleanup', async () => {
    mockProjectsListFailedDocumentSourceCleanups
      .mockRejectedValueOnce(new ApiError('Cleanup backlog unavailable', 503))
      .mockResolvedValueOnce({
        events: [
          {
            id: 'event-orphan-cleanup-failed',
            project_id: 'proj-1',
            page_id: null,
            document_source_id: 'source-orphan',
            retry_of_document_event_id: null,
            actor_user_id: 'user-alice',
            event_type: 'source_storage_delete_failed',
            event_metadata: {
              storage_key: 'document-sources/proj-1/source-orphan.txt',
              error: 'Object store unavailable',
            },
            created_at: '2026-06-04T12:05:00Z',
          },
        ],
        total: 1,
      });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Unable to load source cleanup backlog')).toBeInTheDocument();
    expect(screen.getByText('Cleanup backlog unavailable')).toBeInTheDocument();
    expect(screen.queryByText('Source Cleanup Backlog')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry cleanup backlog/i }));

    expect(await screen.findByText('Source Cleanup Backlog')).toBeInTheDocument();
    expect(screen.getByText('document-sources/proj-1/source-orphan.txt')).toBeInTheDocument();
  });

  it('lets admins retry failed source cleanup events from document activity', async () => {
    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    expect(screen.getByRole('columnheader', { name: 'RAG Provenance' })).toBeInTheDocument();
    expect(screen.getByText('RAG by Alice Manager')).toBeInTheDocument();
    expect(screen.getByText(/RAG added .*2026.*via Upload/)).toBeInTheDocument();
    expect(screen.getByText(/Source supplied by Alice Manager/)).toBeInTheDocument();
    expect(screen.getByText('Ingest job ingest-1')).toBeInTheDocument();
    expect(screen.getByText('Retained source source-current')).toBeInTheDocument();
    expect(screen.getByText('stored in s3 - 1.0 KB - sha256:abcdef1234')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /show activity/i }));

    expect(await screen.findByText('Source Storage Delete Failed')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /retry source cleanup event event-failed-1/i }));

    await waitFor(() => {
      expect(mockProjectsRetryDocumentSourceCleanup).toHaveBeenCalledWith('proj-1', 'event-failed-1');
    });
  });

  it('surfaces project-level source cleanup failures without a document row', async () => {
    mockProjectsListFailedDocumentSourceCleanups.mockResolvedValue({
      events: [
        {
          id: 'event-orphan-cleanup-failed',
          project_id: 'proj-1',
          page_id: null,
          document_source_id: 'source-orphan',
          retry_of_document_event_id: null,
          actor_user_id: 'user-alice',
          event_type: 'source_storage_delete_failed',
          event_metadata: {
            reason: 'upload_ingest_rollback',
            orphaned_source: true,
            storage_backend: 's3',
            storage_key: 'document-sources/proj-1/source-orphan.txt',
            error: 'Object store unavailable',
          },
          created_at: '2026-06-04T12:05:00Z',
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Source Cleanup Backlog')).toBeInTheDocument();
    expect(screen.getByText('document-sources/proj-1/source-orphan.txt')).toBeInTheDocument();
    expect(screen.getByText('No document row attached')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry source cleanup event event-orphan-cleanup-failed/i }));

    await waitFor(() => {
      expect(mockProjectsRetryDocumentSourceCleanup).toHaveBeenCalledWith('proj-1', 'event-orphan-cleanup-failed');
    });
  });

  it('surfaces document activity load failures instead of no recorded activity', async () => {
    mockProjectsListDocumentEvents
      .mockRejectedValueOnce(new ApiError('Document activity unavailable', 503))
      .mockResolvedValueOnce({
        events: [
          {
            id: 'event-latest-1',
            project_id: 'proj-1',
            page_id: 'page-1',
            document_source_id: 'source-current',
            actor_user_id: 'user-alice',
            event_type: 'reindex',
            event_metadata: { chunks: 3 },
            created_at: '2026-06-04T12:10:00Z',
          },
        ],
        total: 1,
      });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.click(screen.getByRole('button', { name: /show activity/i }));

    expect(await screen.findByText('Unable to load document activity')).toBeInTheDocument();
    expect(screen.getByText('Document activity unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No recorded activity')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry activity/i }));

    expect(await screen.findByText('Reindex')).toBeInTheDocument();
  });

  it('pages through older document activity events', async () => {
    mockProjectsListDocumentEvents
      .mockResolvedValueOnce({
        events: [
          {
            id: 'event-latest-1',
            project_id: 'proj-1',
            page_id: 'page-1',
            document_source_id: 'source-current',
            actor_user_id: 'user-alice',
            event_type: 'reindex',
            event_metadata: { chunks: 3 },
            created_at: '2026-06-04T12:10:00Z',
          },
        ],
        total: 75,
      })
      .mockResolvedValueOnce({
        events: [
          {
            id: 'event-older-1',
            project_id: 'proj-1',
            page_id: 'page-1',
            document_source_id: 'source-current',
            actor_user_id: 'user-alice',
            event_type: 'upload',
            event_metadata: { filename: 'source.txt' },
            created_at: '2026-06-04T11:00:00Z',
          },
        ],
        total: 75,
      });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.click(screen.getByRole('button', { name: /show activity/i }));

    expect(await screen.findByText('Showing 1-1 of 75 events')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /older/i }));

    await waitFor(() => {
      expect(mockProjectsListDocumentEvents).toHaveBeenLastCalledWith('proj-1', 'page-1', 50, 50);
    });
  });

  it('renders crawl ingest activity with crawl provenance metadata', async () => {
    mockProjectsListDocumentEvents.mockResolvedValue({
      events: [
        {
          id: 'event-crawl-1',
          project_id: 'proj-1',
          page_id: 'page-1',
          document_source_id: null,
          actor_user_id: 'user-alice',
          event_type: 'crawl_ingest',
          event_metadata: {
            action: 'created',
            url: 'https://example.com/guide',
            title: 'Enterprise Guide',
            chunks_created: 3,
            sitemap_url: 'https://example.com/sitemap.xml',
            crawl_run_id: 'crawl-run-1',
          },
          created_at: '2026-06-04T12:10:00Z',
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.click(screen.getByRole('button', { name: /show activity/i }));

    expect(await screen.findByText('Crawl Ingest')).toBeInTheDocument();
    expect(screen.getByText(/Created from crawl - Enterprise Guide - 3 chunks - sitemap https:\/\/example\.com\/sitemap\.xml/)).toBeInTheDocument();
  });

  it('pages through older indexed documents', async () => {
    mockProjectsListDocuments.mockImplementation((_projectId: string, skip?: number) => Promise.resolve(
      skip === 50
        ? {
          documents: [
            {
              ...MOCK_DOCUMENT,
              page_id: 'page-older-1',
              title: 'Archive Brief',
              url: 'archive.txt',
              source_label: 'archive.txt',
              source_filename: 'archive.txt',
              created_by_user_id: 'user-alice',
              rag_added_at: '2026-06-03T12:00:00Z',
            },
          ],
          total: 75,
        }
        : { documents: [MOCK_DOCUMENT], total: 75 }
    ));

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Implementation Plan')).toBeInTheDocument();
    expect(screen.getByText('Showing 1-1 of 75 indexed documents.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /older/i }));

    expect(await screen.findByText('Archive Brief')).toBeInTheDocument();
    expect(screen.getByText('Showing 51-51 of 75 indexed documents.')).toBeInTheDocument();
    expect(mockProjectsListDocuments).toHaveBeenLastCalledWith('proj-1', 50, 50);
  });

  it('submits a retention override reason for protected document deletion', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
    mockProjectsListDocuments.mockResolvedValue({
      documents: [
        {
          ...MOCK_DOCUMENT,
          retention_policy: 'permanent',
          legal_hold: true,
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.click(screen.getByRole('button', { name: /retention override for implementation plan/i }));
    await userEvent.type(screen.getByLabelText(/override reason/i), 'Approved by legal');
    await userEvent.type(screen.getByLabelText(/approval reference/i), 'LEGAL-42');
    await userEvent.click(screen.getByRole('button', { name: /^override$/i }));

    await waitFor(() => {
      expect(mockProjectsDeleteDocumentWithRetentionOverride).toHaveBeenCalledWith(
        'proj-1',
        'page-1',
        {
          override_reason: 'Approved by legal',
          approval_reference: 'LEGAL-42',
        }
      );
    });
    confirmSpy.mockRestore();
  });

  it('requests approval for protected document deletion from the override form', async () => {
    mockProjectsListDocuments.mockResolvedValue({
      documents: [
        {
          ...MOCK_DOCUMENT,
          retention_policy: 'permanent',
          legal_hold: true,
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    await screen.findByText('Implementation Plan');
    await userEvent.click(screen.getByRole('button', { name: /retention override for implementation plan/i }));
    await userEvent.type(screen.getByLabelText(/override reason/i), 'Approved by legal');
    await userEvent.type(screen.getByLabelText(/approval reference/i), 'LEGAL-42');
    await userEvent.click(screen.getByRole('button', { name: /request approval/i }));

    await waitFor(() => {
      expect(mockProjectsCreateRetentionApprovalRequest).toHaveBeenCalledWith(
        'proj-1',
        'page-1',
        {
          reason: 'Approved by legal',
          approval_reference: 'LEGAL-42',
        }
      );
    });
  });

  it('reviews pending retention approval requests from the approval queue', async () => {
    mockProjectsListRetentionApprovalRequests.mockResolvedValue({
      approvals: [
        {
          id: 'approval-1',
          project_id: 'proj-1',
          page_id: 'page-1',
          document_source_id: 'source-current',
          status: 'pending',
          requested_by_user_id: 'user-alice',
          reviewed_by_user_id: null,
          consumed_by_user_id: null,
          request_reason: 'Approved by legal',
          review_note: null,
          approval_reference: 'LEGAL-42',
          retention_block_reason: 'Document retention policy is permanent',
          document_title: 'Implementation Plan',
          document_url: 'source.txt',
          request_metadata: {},
          created_at: '2026-06-04T12:00:00Z',
          updated_at: '2026-06-04T12:00:00Z',
          reviewed_at: null,
          consumed_at: null,
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Retention Approvals')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/review note for implementation plan/i), 'Looks valid');
    await userEvent.click(screen.getByRole('button', { name: /approve retention request approval-1/i }));

    await waitFor(() => {
      expect(mockProjectsReviewRetentionApprovalRequest).toHaveBeenCalledWith(
        'proj-1',
        'approval-1',
        {
          status: 'approved',
          note: 'Looks valid',
        }
      );
    });
  });

  it('uses an approved retention request as the deletion approval reference', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
    mockProjectsListDocuments.mockResolvedValue({
      documents: [
        {
          ...MOCK_DOCUMENT,
          retention_policy: 'permanent',
          legal_hold: true,
        },
      ],
      total: 1,
    });
    mockProjectsListRetentionApprovalRequests.mockResolvedValue({
      approvals: [
        {
          id: 'approval-1',
          project_id: 'proj-1',
          page_id: 'page-1',
          document_source_id: 'source-current',
          status: 'approved',
          requested_by_user_id: 'user-alice',
          reviewed_by_user_id: 'admin',
          consumed_by_user_id: null,
          request_reason: 'Approved by legal',
          review_note: 'Looks valid',
          approval_reference: 'LEGAL-42',
          retention_block_reason: 'Document retention policy is permanent',
          document_title: 'Implementation Plan',
          document_url: 'source.txt',
          request_metadata: {},
          created_at: '2026-06-04T12:00:00Z',
          updated_at: '2026-06-04T12:05:00Z',
          reviewed_at: '2026-06-04T12:05:00Z',
          consumed_at: null,
        },
      ],
      total: 1,
    });

    render(<DocumentInventory projectId="proj-1" />, { wrapper: Wrapper });

    expect(await screen.findByText('Retention Approvals')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /use approved retention request approval-1/i }));

    expect(screen.getByLabelText(/override reason/i)).toHaveValue('Approved by legal');
    expect(screen.getByLabelText(/approval reference/i)).toHaveValue('LEGAL-42');

    await userEvent.click(screen.getByRole('button', { name: /^override$/i }));

    await waitFor(() => {
      expect(mockProjectsDeleteDocumentWithRetentionOverride).toHaveBeenCalledWith(
        'proj-1',
        'page-1',
        {
          override_reason: 'Approved by legal',
          approval_reference: 'LEGAL-42',
        }
      );
    });
    confirmSpy.mockRestore();
  });
});

// ---------------------------------------------------------------------------
// TaskRegistryPanel
// ---------------------------------------------------------------------------

import { TaskRegistryPanel } from '@/components/tasks/TaskRegistryPanel';

describe('TaskRegistryPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockTasksList.mockResolvedValue({
      tasks: [
        {
          task_id: 'task-failed-1',
          status: 'FAILURE',
          result: null,
          task_type: 'generate_strategy',
          project_id: 'proj-1',
          resource_type: 'strategy_run',
          resource_id: 'run-1',
          initiated_by_user_id: 'user-alice',
          queued_at: '2026-06-04T12:00:00Z',
          updated_at: '2026-06-04T12:05:00Z',
          completed_at: '2026-06-04T12:05:00Z',
          error: 'Model call failed',
        },
      ],
      total: 1,
    });
    mockTasksRetry.mockResolvedValue({
      task_id: 'task-retry-1',
      status: 'PENDING',
      result: null,
      task_type: 'generate_strategy',
    });
    mockTasksReconcileStale.mockResolvedValue({
      status: 'ok',
      reconciled: 1,
      task_ids: ['task-failed-1'],
      stale_after_minutes: 30,
      include_pending: true,
    });
  });

  it('lists tracked tasks and retries failed non-crawl jobs', async () => {
    render(<TaskRegistryPanel />, { wrapper: Wrapper });

    expect(await screen.findByText('generate strategy')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^retry$/i }));

    await waitFor(() => {
      expect(mockTasksRetry).toHaveBeenCalledWith('task-failed-1');
    });
  });

  it('shows durable result summaries for completed tasks', async () => {
    mockTasksList.mockResolvedValueOnce({
      tasks: [
        {
          task_id: 'task-cleanup-1',
          status: 'SUCCESS',
          result: { deleted: 2, failed: 0, vector_chunks_deleted: 6 },
          task_type: 'retention_cleanup',
          project_id: 'proj-1',
          resource_type: 'project',
          resource_id: 'proj-1',
          initiated_by_user_id: 'user-alice',
          queued_at: '2026-06-04T12:00:00Z',
          updated_at: '2026-06-04T12:05:00Z',
          completed_at: '2026-06-04T12:05:00Z',
          error: null,
        },
      ],
      total: 1,
    });

    render(<TaskRegistryPanel />, { wrapper: Wrapper });

    expect(await screen.findByText('retention cleanup')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: /details/i })).toBeInTheDocument();
    expect(screen.getByText(/Result: deleted 2, failed 0, vector chunks deleted 6/i)).toBeInTheDocument();
  });

  it('pages through older task registry rows', async () => {
    const latestTask = {
      task_id: 'task-latest-1',
      status: 'SUCCESS',
      result: { status: 'ok' },
      task_type: 'analyze_coverage',
      project_id: 'proj-1',
      resource_type: 'project',
      resource_id: 'proj-1',
      initiated_by_user_id: 'user-alice',
      queued_at: '2026-06-04T12:00:00Z',
      updated_at: '2026-06-04T12:05:00Z',
      completed_at: '2026-06-04T12:05:00Z',
      error: null,
    };
    const olderTask = {
      ...latestTask,
      task_id: 'task-older-1',
      status: 'FAILURE',
      result: null,
      task_type: 'retention_cleanup',
      queued_at: '2026-06-03T12:00:00Z',
      updated_at: '2026-06-03T12:05:00Z',
      completed_at: '2026-06-03T12:05:00Z',
      error: 'Cleanup failed after worker restart',
    };
    mockTasksList.mockImplementation(({ skip }: { skip?: number }) => Promise.resolve(
      skip === 20
        ? { tasks: [olderTask], total: 21 }
        : { tasks: [latestTask], total: 21 }
    ));

    render(<TaskRegistryPanel />, { wrapper: Wrapper });

    expect(await screen.findByText('analyze coverage')).toBeInTheDocument();
    expect(screen.getByText('Showing 1-1 of 21 tasks')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /older/i }));

    expect(await screen.findByText('retention cleanup')).toBeInTheDocument();
    expect(screen.getByText('Showing 21-21 of 21 tasks')).toBeInTheDocument();
    expect(mockTasksList).toHaveBeenLastCalledWith({ skip: 20, limit: 20 });
  });

  it('reconciles stale tasks with the pending-row safety flag', async () => {
    render(<TaskRegistryPanel />, { wrapper: Wrapper });

    await screen.findByText('generate strategy');
    await userEvent.click(screen.getByLabelText(/include pending rows/i));
    await userEvent.click(screen.getByRole('button', { name: /reconcile stale/i }));

    await waitFor(() => {
      expect(mockTasksReconcileStale).toHaveBeenCalledWith({ include_pending: true, limit: 100 });
    });
    expect(await screen.findByText(/Last reconcile: 1 stale task after 30 minutes, including pending rows./)).toBeInTheDocument();
    expect(screen.getByText(/Task IDs: task-failed-1/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// NextActionCard & getProjectStage
// ---------------------------------------------------------------------------

import { NextActionCard, getProjectStage, ProgressStepper } from '@/components/ui/NextActionCard';
import ProjectsPage from '@/app/(dashboard)/projects/page';

describe('NextActionCard', () => {
  it('renders the correct label and description for no_project stage', () => {
    render(<NextActionCard stage="no_project" />);

    expect(screen.getByText('Get Started')).toBeInTheDocument();
    expect(screen.getByText('Create your first project to begin analyzing content gaps.')).toBeInTheDocument();
    expect(screen.getByText('Create Project')).toBeInTheDocument();
  });

  it('renders the correct content for no_ontology stage', () => {
    render(<NextActionCard stage="no_ontology" />);

    expect(screen.getByText('Generate Topic Ontology')).toBeInTheDocument();
    expect(screen.getByText('Generate Ontology')).toBeInTheDocument();
  });

  it('renders the correct content for no_coverage stage', () => {
    render(<NextActionCard stage="no_coverage" />);

    expect(screen.getByText('Analyze Coverage')).toBeInTheDocument();
    expect(screen.getByText('Run Analysis')).toBeInTheDocument();
  });

  it('renders the correct content for complete stage', () => {
    render(<NextActionCard stage="complete" />);

    expect(screen.getByText('Strategy Ready')).toBeInTheDocument();
    expect(screen.getByText('View Strategy')).toBeInTheDocument();
  });

  it('links to the correct href for each stage', () => {
    const { container } = render(<NextActionCard stage="no_ontology" />);

    const link = container.querySelector('a[href="/coverage"]');
    expect(link).toBeInTheDocument();
  });

  it('renders secondary link for no_seo stage', () => {
    render(<NextActionCard stage="no_seo" />);

    expect(screen.getByText('Skip to competitors')).toBeInTheDocument();
    const link = screen.getByText('Skip to competitors').closest('a');
    expect(link).toHaveAttribute('href', '/competitors');
  });

  it('renders compact variant without "Next Step" label', () => {
    render(<NextActionCard stage="no_project" compact />);

    expect(screen.queryByText('Next Step')).not.toBeInTheDocument();
    expect(screen.getByText('Create Project')).toBeInTheDocument();
  });

  it('renders full variant with "Next Step" label', () => {
    render(<NextActionCard stage="no_project" />);

    expect(screen.getByText('Next Step')).toBeInTheDocument();
  });
});

describe('getProjectStage', () => {
  it('returns no_project when project is null', () => {
    expect(getProjectStage(null)).toBe('no_project');
  });

  it('returns no_domain when domain_count is 0', () => {
    expect(getProjectStage({ domain_count: 0 })).toBe('no_domain');
  });

  it('returns not_crawled when hasCrawled is false', () => {
    expect(getProjectStage({ domain_count: 1 }, { hasCrawled: false })).toBe('not_crawled');
  });

  it('returns no_ontology when hasOntology is false', () => {
    expect(getProjectStage({ domain_count: 1 }, { hasCrawled: true, hasOntology: false })).toBe('no_ontology');
  });

  it('returns no_coverage when hasCoverage is false', () => {
    expect(
      getProjectStage({ domain_count: 1 }, { hasCrawled: true, hasOntology: true, hasCoverage: false })
    ).toBe('no_coverage');
  });

  it('returns no_seo when hasSeo is false', () => {
    expect(
      getProjectStage(
        { domain_count: 1 },
        { hasCrawled: true, hasOntology: true, hasCoverage: true, hasSeo: false }
      )
    ).toBe('no_seo');
  });

  it('returns no_competitors when hasCompetitors is false', () => {
    expect(
      getProjectStage(
        { domain_count: 1 },
        { hasCrawled: true, hasOntology: true, hasCoverage: true, hasSeo: true, hasCompetitors: false }
      )
    ).toBe('no_competitors');
  });

  it('returns ready when hasStrategy is false but everything else is true', () => {
    expect(
      getProjectStage(
        { domain_count: 1 },
        { hasCrawled: true, hasOntology: true, hasCoverage: true, hasSeo: true, hasCompetitors: true, hasStrategy: false }
      )
    ).toBe('ready');
  });

  it('returns complete when all flags are true', () => {
    expect(
      getProjectStage(
        { domain_count: 1 },
        { hasCrawled: true, hasOntology: true, hasCoverage: true, hasSeo: true, hasCompetitors: true, hasStrategy: true }
      )
    ).toBe('complete');
  });
});

describe('ProgressStepper', () => {
  it('renders all 8 workflow step labels', () => {
    render(<ProgressStepper currentStage="no_project" />);

    expect(screen.getByText('Project')).toBeInTheDocument();
    expect(screen.getByText('Domain')).toBeInTheDocument();
    expect(screen.getByText('Crawl')).toBeInTheDocument();
    expect(screen.getByText('Ontology')).toBeInTheDocument();
    expect(screen.getByText('Coverage')).toBeInTheDocument();
    expect(screen.getByText('SEO')).toBeInTheDocument();
    expect(screen.getByText('Competitors')).toBeInTheDocument();
    expect(screen.getByText('Strategy')).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Dashboard page resilience
// ---------------------------------------------------------------------------

import DashboardPage from '@/app/(dashboard)/page';
import CoveragePage from '@/app/(dashboard)/coverage/page';
import SEOPage from '@/app/(dashboard)/seo/page';
import CompetitorsPage from '@/app/(dashboard)/competitors/page';
import GapsPage from '@/app/(dashboard)/gaps/page';

describe('Dashboard page resilience', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('surfaces dashboard project load failures instead of first-project onboarding', async () => {
    mockProjectsList.mockRejectedValueOnce(new ApiError('Project service unavailable', 503));

    render(<DashboardPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load project workspace');
    expect(screen.getByText('Project service unavailable')).toBeInTheDocument();
    expect(screen.getByRole('link', {name:'Open projects'})).toHaveAttribute('href','/projects');
    expect(screen.queryByText('Open gaps')).not.toBeInTheDocument();
    expect(screen.queryByText('Create your first project to begin analyzing content gaps.')).not.toBeInTheDocument();
  });

  it('surfaces coverage project load failures instead of no-project setup guidance', async () => {
    mockProjectsList.mockRejectedValueOnce(new ApiError('Project service unavailable', 503));

    render(<CoveragePage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load projects');
    expect(screen.getByText('Project service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No projects to analyze')).not.toBeInTheDocument();
  });

  it('surfaces SEO opportunity failures instead of no SEO data', async () => {
    mockProjectsList.mockResolvedValueOnce([{ id: 'proj-1', name: 'SEO Project', domain_count: 1 }]);
    mockSeoOpportunities.mockRejectedValueOnce(new ApiError('SEO service unavailable', 503));

    render(<SEOPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load SEO opportunities');
    expect(screen.getByText('SEO service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No SEO data yet')).not.toBeInTheDocument();
  });

  it('surfaces competitor list failures instead of an empty competitor state', async () => {
    mockProjectsList.mockResolvedValueOnce([{ id: 'proj-1', name: 'Competitive Project', domain_count: 1 }]);
    mockCompetitorsList.mockRejectedValueOnce(new ApiError('Competitor service unavailable', 503));

    render(<CompetitorsPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load competitors');
    expect(screen.getByText('Competitor service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No competitors tracked yet')).not.toBeInTheDocument();
  });

  it('surfaces add-competitor sitemap validation failures to operators', async () => {
    mockProjectsList.mockResolvedValueOnce([{ id: 'proj-1', name: 'Competitive Project', domain_count: 1 }]);
    mockCompetitorsList.mockResolvedValueOnce([]);
    mockCompetitorsAdd.mockRejectedValueOnce(
      new ApiError('Configured competitor sitemap URL cannot include credentials or fragments', 400)
    );

    render(<CompetitorsPage />, { wrapper: Wrapper });

    await userEvent.click(await screen.findByRole('button', { name: /add competitor/i }));
    await userEvent.type(screen.getByPlaceholderText('https://competitor.com'), ' https://competitor.example ');
    await userEvent.type(screen.getByPlaceholderText('Name (optional)'), '   ');
    await userEvent.type(
      screen.getByPlaceholderText('https://competitor.com/sitemap.xml'),
      ' https://user:pass@competitor.example/sitemap.xml#frag '
    );
    await userEvent.click(screen.getByRole('button', { name: /^add$/i }));

    await waitFor(() => {
      expect(mockCompetitorsAdd).toHaveBeenCalledWith('proj-1', {
        url: 'https://competitor.example',
        name: undefined,
        sitemap_url: 'https://user:pass@competitor.example/sitemap.xml#frag',
      });
    });
    expect(mockToastError).toHaveBeenCalledWith(
      'Failed to add competitor: Configured competitor sitemap URL cannot include credentials or fragments'
    );
  });

  it('surfaces competitor sitemap update validation failures to operators', async () => {
    mockProjectsList.mockResolvedValueOnce([{ id: 'proj-1', name: 'Competitive Project', domain_count: 1 }]);
    mockCompetitorsList.mockResolvedValueOnce([
      {
        id: 'comp-1',
        url: 'https://competitor.example',
        name: 'Competitor One',
        sitemap_url: 'https://competitor.example/sitemap.xml',
        page_count: 12,
        last_analyzed: null,
      },
    ]);
    mockCompetitorsComparison.mockResolvedValueOnce({ competitors: [] });
    mockCompetitorsUpdate.mockRejectedValueOnce(
      new ApiError('Configured competitor sitemap URL must stay on the competitor host', 400)
    );

    render(<CompetitorsPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Competitor One')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /edit competitor competitor one/i }));
    await userEvent.clear(screen.getByLabelText('Sitemap URL for https://competitor.example'));
    await userEvent.type(
      screen.getByLabelText('Sitemap URL for https://competitor.example'),
      'https://other.example/sitemap.xml'
    );
    await userEvent.click(screen.getByRole('button', { name: /save competitor competitor one/i }));

    await waitFor(() => {
      expect(mockCompetitorsUpdate).toHaveBeenCalledWith('proj-1', 'comp-1', {
        name: 'Competitor One',
        sitemap_url: 'https://other.example/sitemap.xml',
      });
    });
    expect(mockToastError).toHaveBeenCalledWith(
      'Failed to update competitor: Configured competitor sitemap URL must stay on the competitor host'
    );
  });

  it('surfaces gap project load failures instead of collaboration setup guidance', async () => {
    mockProjectsList.mockRejectedValueOnce(new ApiError('Project service unavailable', 503));

    render(<GapsPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load projects');
    expect(screen.getByText('Project service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No projects to analyze')).not.toBeInTheDocument();
  });
});

describe('ProjectsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectsList.mockResolvedValue([
      {
        id: 'proj-1',
        name: 'Retained Project',
        description: 'Contains protected retained sources',
        org_id: 'org-1',
        created_at: '2026-06-04T12:00:00Z',
        domain_count: 1,
      },
    ]);
    mockProjectsDelete.mockRejectedValue(
      new ApiError('Project contains retention-protected documents', 409, {
        error: 'Project contains retention-protected documents',
        blockers: [
          {
            page_id: 'page-legal',
            document_source_id: 'source-legal',
            url: 'source.pdf',
            title: 'Protected source',
            reason: 'Document is under legal hold',
            retention_policy: 'standard',
            retention_expires_at: null,
            legal_hold: true,
          },
        ],
      })
    );
  });

  it('shows a retryable project list failure instead of the no-project empty state', async () => {
    mockProjectsList.mockRejectedValueOnce(new ApiError('Project service unavailable', 503));

    render(<ProjectsPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load projects');
    expect(screen.getByText('Project service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No projects yet')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry projects/i }));

    expect(await screen.findByText('Retained Project')).toBeInTheDocument();
  });

  it('shows retention blockers when project deletion is refused', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<ProjectsPage />, { wrapper: Wrapper });

    await screen.findByText('Retained Project');
    await userEvent.click(screen.getByRole('button', { name: /delete retained project/i }));

    await waitFor(() => {
      expect(mockProjectsDelete).toHaveBeenCalled();
    });
    expect(mockProjectsDelete.mock.calls[0][0]).toBe('proj-1');
    expect(await screen.findByText(/Project deletion blocked:/)).toBeInTheDocument();
    expect(screen.getByText('Protected source')).toBeInTheDocument();
    expect(screen.getByText('Document is under legal hold')).toBeInTheDocument();
    confirmSpy.mockRestore();
  });
});

// ---------------------------------------------------------------------------
// ProjectWorkspacePage
// ---------------------------------------------------------------------------

import ProjectWorkspacePage from '@/app/(dashboard)/projects/[projectId]/page';

describe('ProjectWorkspacePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectsGet.mockResolvedValue({
      id: 'proj-1',
      name: 'Workspace Project',
      description: 'Enterprise workspace',
      org_id: 'org-1',
      created_at: '2026-06-04T12:00:00Z',
      domain_count: 1,
    });
    mockProjectsListDomains.mockResolvedValue([
      {
        id: 'domain-1',
        url: 'https://example.com',
        sitemap_url: null,
        crawl_delay_seconds: null,
        crawl_robots_policy: 'respect',
        crawl_max_concurrency: 1,
        page_count: 4,
        last_crawl: null,
        crawl_status: 'completed',
      },
    ]);
    mockCoverageGetOntology.mockResolvedValue({ tree: [], total_nodes: 0 });
    mockCoverageHeatmap.mockResolvedValue({ data: [], total_topics: 0 });
    mockGapsList.mockResolvedValue({ gaps: [], total: 0 });
    mockSeoOpportunities.mockResolvedValue({ opportunities: [] });
    mockCompetitorsList.mockResolvedValue([]);
    mockStrategyList.mockResolvedValue([]);
    mockProjectsListCrawlRuns.mockResolvedValue([]);
    mockProjectMembersList.mockResolvedValue([]);
    mockProjectsListDocuments.mockResolvedValue({ documents: [], total: 0 });
    mockProjectsListDocumentEvents.mockResolvedValue({ events: [], total: 0 });
    mockProjectsListFailedDocumentSourceCleanups.mockResolvedValue({ events: [], total: 0 });
    mockProjectsListRetentionApprovalRequests.mockResolvedValue({ approvals: [], total: 0 });
  });

  it('updates domain and document counts only after the crawl retry finishes', async () => {
    mockProjectsListDomains.mockResolvedValueOnce([{
      id: 'domain-1', url: 'https://example.com', page_count: 0, crawl_status: 'failed',
    }]);
    mockProjectsListCrawlRuns.mockResolvedValueOnce([{
      id: 'run-1', domain_id: 'domain-1', status: 'failed',
    }]);
    mockProjectsRetryCrawlRun.mockResolvedValueOnce({ task_id: 'retry-1' });
    let finish!: (value: { status: string }) => void;
    mockCrawlStatus.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    render(<ProjectWorkspacePage />, { wrapper: Wrapper });
    await userEvent.click(await screen.findByRole('button', { name: 'Retry Crawl' }));
    await waitFor(() => expect(mockCrawlStatus).toHaveBeenCalledWith('retry-1'));
    expect(mockProjectsListDomains).toHaveBeenCalledTimes(1);
    expect(mockProjectsListDocuments).toHaveBeenCalledTimes(1);
    finish({ status: 'SUCCESS' });
    expect(await screen.findByText(/4 pages · completed/)).toBeInTheDocument();
    expect(mockProjectsListDocuments).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('button', { name: 'Retry Crawl' })).not.toBeInTheDocument();
  });

  it('warns when workflow data fails instead of silently locking steps', async () => {
    mockProjectsListDomains.mockRejectedValueOnce(new ApiError('Domain service unavailable', 503));

    render(<ProjectWorkspacePage />, { wrapper: Wrapper });

    expect((await screen.findAllByText('Workspace Project')).length).toBeGreaterThan(0);
    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load domains');
    expect(screen.getByText('Domain service unavailable')).toBeInTheDocument();
  });

  it('surfaces add-domain sitemap validation failures to operators', async () => {
    mockProjectsGet.mockResolvedValueOnce({
      id: 'proj-1',
      name: 'Workspace Project',
      description: 'Enterprise workspace',
      org_id: 'org-1',
      created_at: '2026-06-04T12:00:00Z',
      domain_count: 0,
    });
    mockProjectsListDomains.mockResolvedValueOnce([]);
    mockProjectsAddDomain.mockRejectedValueOnce(
      new ApiError('Configured sitemap URL cannot include credentials or fragments', 400)
    );

    render(<ProjectWorkspacePage />, { wrapper: Wrapper });

    await screen.findByRole('heading', { name: 'Workspace Project' });
    await userEvent.click(screen.getByRole('button', { name: /^add domain$/i }));
    await userEvent.type(screen.getByPlaceholderText('https://example.com'), 'https://example.com');
    await userEvent.type(screen.getByPlaceholderText('Sitemap URL'), 'https://user:pass@example.com/sitemap.xml#frag');
    await userEvent.click(screen.getByRole('button', { name: /^add$/i }));

    await waitFor(() => {
      expect(mockProjectsAddDomain).toHaveBeenCalledWith('proj-1', {
        url: 'https://example.com',
        sitemap_url: 'https://user:pass@example.com/sitemap.xml#frag',
        crawl_delay_seconds: null,
        crawl_robots_policy: 'respect',
        crawl_max_concurrency: 1,
      });
    });
    expect(mockToastError).toHaveBeenCalledWith(
      'Failed to add domain: Configured sitemap URL cannot include credentials or fragments'
    );
  });

  it('surfaces domain sitemap update validation failures to operators', async () => {
    mockProjectsUpdateDomain.mockRejectedValueOnce(
      new ApiError('Configured sitemap URL must stay on the domain host', 400)
    );

    render(<ProjectWorkspacePage />, { wrapper: Wrapper });

    await screen.findByRole('heading', { name: 'Workspace Project' });
    await userEvent.type(screen.getByPlaceholderText('Sitemap URL'), 'https://other.example/sitemap.xml');
    await userEvent.click(screen.getByRole('button', { name: /^save$/i }));

    await waitFor(() => {
      expect(mockProjectsUpdateDomain).toHaveBeenCalledWith('proj-1', 'domain-1', {
        sitemap_url: 'https://other.example/sitemap.xml',
        crawl_delay_seconds: null,
        crawl_robots_policy: 'respect',
        crawl_max_concurrency: 1,
      });
    });
    expect(mockToastError).toHaveBeenCalledWith(
      'Failed to update domain: Configured sitemap URL must stay on the domain host'
    );
  });
});

// ---------------------------------------------------------------------------
// ReportsPage
// ---------------------------------------------------------------------------

import ReportsPage from '@/app/(dashboard)/reports/page';

describe('ReportsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectsList.mockResolvedValue([{ id: 'proj-1', name: 'Example Project' }]);
    mockStrategyRuns.mockResolvedValue([
      {
        id: 'run-new',
        task_id: 'task-new',
        status: 'completed',
        initiated_by_user_id: 'user_test_456',
        llm_provider: 'openai',
        llm_model: 'gpt-4o-mini',
        llm_attempts: [{ provider: 'openai', model: 'gpt-4o-mini', status: 'succeeded' }],
        prompt_version: 'strategy-v8',
        input_counts: {
          gaps: 2,
          input_quality: {
            warning_count: 1,
            info_count: 0,
            warnings: [
              {
                code: 'stale_latest_seo_fetched_at',
                severity: 'warning',
                field: 'latest_seo_fetched_at',
                message: 'latest seo fetched at is 45 days old.',
                age_days: 45,
                threshold_days: 30,
              },
            ],
            sitemap_signal_counts: {
              sitemap_url_type_gap_segments: 1,
              sitemap_intent_gap_segments: 1,
              sitemap_depth_gap_segments: 0,
              sitemap_topic_gap_segments: 1,
              query_intent_coverage_gaps: 1,
            },
          },
        },
        source_timestamps: {},
        sitemap_comparison_snapshot: {
          owned_page_count: 12,
          competitor_page_count: 37,
          owned_sitemap_sources: [
            {
              source_id: 'sitemap:source:owned:https-owner-example',
              source_type: 'owned',
              label: 'Owner Example',
              url: 'https://owner.example',
              sitemap_url: 'https://owner.example/sitemap.xml',
              page_count: 12,
              indexed_page_count: 12,
              pages_with_sitemap_metadata: 10,
              pages_with_sitemap_lastmod: 8,
              metadata_coverage: 0.83,
              latest_sitemap_lastmod: '2026-06-04T10:00:00Z',
            },
          ],
          competitor_sitemap_sources: [
            {
              source_id: 'sitemap:source:competitor:https-competitor-example',
              source_type: 'competitor',
              label: 'Competitor Example',
              url: 'https://competitor.example',
              sitemap_url: 'https://competitor.example/sitemap.xml',
              page_count: 37,
              indexed_page_count: 37,
              pages_with_sitemap_metadata: 31,
              pages_with_sitemap_lastmod: 21,
              metadata_coverage: 0.84,
              latest_sitemap_lastmod: '2026-06-04T09:00:00Z',
            },
          ],
          url_type_gaps: [
            {
              source_id: 'sitemap:url_type:comparison',
              segment: 'comparison',
              owned: 0,
              competitors: 4,
              delta: 4,
            },
          ],
          topic_coverage_gaps: [
            {
              source_id: 'sitemap:topic:pricing-comparison',
              topic: 'Pricing Comparison',
              owned: 0,
              competitors: 2,
              delta: 2,
              competitor_examples: [
                {
                  url: 'https://competitor.example/compare/pricing',
                  title: 'Pricing comparison guide',
                },
              ],
            },
          ],
          intent_gaps: [
            {
              source_id: 'sitemap:intent:conversion',
              segment: 'conversion',
              owned: 1,
              competitors: 5,
              delta: 4,
            },
          ],
          freshness_comparison: [
            {
              source_id: 'sitemap:freshness:fresh-30d',
              segment: 'fresh_30d',
              owned: 3,
              competitors: 12,
              delta: 9,
            },
          ],
          query_intent_coverage: {
            gaps: [
              {
                source_id: 'sitemap:query_intent:comparison',
                intent: 'comparison',
                query_keywords: 2,
                query_volume: 2500,
                avg_intent_confidence: 0.83,
                owned_sitemap_pages: 0,
                competitor_sitemap_pages: 3,
                competitor_minus_owned_pages: 3,
                top_keywords: [
                  {
                    keyword: 'best csip alternatives',
                    volume: 1500,
                    gap_topic: 'alternatives',
                  },
                ],
              },
            ],
          },
        },
        recommendation_count: 2,
        summary: null,
        error: null,
        queued_at: '2026-06-04T12:00:00Z',
        started_at: '2026-06-04T12:01:00Z',
        completed_at: '2026-06-04T12:05:00Z',
        updated_at: '2026-06-04T12:05:00Z',
      },
      {
        id: 'run-old',
        task_id: 'task-old',
        status: 'completed',
        initiated_by_user_id: 'user_test_456',
        llm_provider: 'openai',
        llm_model: 'gpt-4o-mini',
        llm_attempts: [{ provider: 'openai', model: 'gpt-4o-mini', status: 'succeeded' }],
        prompt_version: 'strategy-v8',
        input_counts: { gaps: 1 },
        source_timestamps: {},
        sitemap_comparison_snapshot: {
          owned_page_count: 10,
          competitor_page_count: 20,
          url_type_gaps: [],
          topic_coverage_gaps: [],
          intent_gaps: [],
          freshness_comparison: [],
          query_intent_coverage: { gaps: [] },
        },
        recommendation_count: 2,
        summary: null,
        error: null,
        queued_at: '2026-06-03T12:00:00Z',
        started_at: '2026-06-03T12:01:00Z',
        completed_at: '2026-06-03T12:05:00Z',
        updated_at: '2026-06-03T12:05:00Z',
      },
    ]);
    mockStrategyList.mockResolvedValue([
      {
        id: 'rec-new',
        strategy_run_id: 'run-new',
        title: 'Refresh comparison page',
        description: 'Refresh the comparison page.',
        priority: 0.86,
        category: 'content_improvement',
        effort_estimate: 'medium',
        impact_estimate: 'high',
        reasoning: 'Supported by sitemap evidence.',
        evidence_items: [
          {
            source_type: 'seo',
            label: 'Comparison query demand',
            source_id: 'keyword:best-csip-alternatives',
            metric: 'query_volume',
            value: 1500,
          },
          {
            source_type: 'gap',
            label: 'Comparison content gap',
            source_id: 'gap-comparison',
          },
          {
            source_type: 'rag',
            label: 'Uploaded positioning notes',
            source_id: 'document-source-positioning',
          },
          {
            source_type: 'analytics',
            label: 'Comparison page traffic',
            metric: 'sessions',
            value: 0,
          },
          {
            source_type: 'sitemap',
            label: 'Owner vs competitor comparison query-intent sitemap coverage',
            source_id: 'sitemap:query_intent:comparison',
            metric: 'competitor_minus_owned_query_intent_pages',
            value: 3,
            url: 'https://competitor.example/compare/pricing',
            observed_at: '2026-06-04T12:05:00Z',
          },
        ],
        status: 'proposed',
        status_updated_by_user_id: null,
        status_updated_at: null,
        created_at: '2026-06-04T12:05:00Z',
      },
      {
        id: 'rec-added',
        strategy_run_id: 'run-new',
        title: 'Build pricing comparison page',
        description: 'Build a pricing comparison page.',
        priority: 0.8,
        category: 'competitive_response',
        effort_estimate: 'medium',
        impact_estimate: 'high',
        reasoning: 'Competitors have comparison assets.',
        evidence_items: [],
        status: 'proposed',
        status_updated_by_user_id: null,
        status_updated_at: null,
        created_at: '2026-06-04T12:05:00Z',
      },
    ]);
    mockStrategyCompareRuns.mockResolvedValue({
      base_run: { id: 'run-old' },
      compare_run: { id: 'run-new' },
      summary: {
        base_total: 2,
        compare_total: 2,
        added: 1,
        removed: 1,
        changed: 1,
        unchanged: 0,
      },
      added: [
        {
          key: 'build-pricing-comparison-page',
          match_score: null,
          priority_delta: null,
          changes: [],
          base: null,
          compare: {
            id: 'rec-added',
            strategy_run_id: 'run-new',
            title: 'Build pricing comparison page',
            description: 'Build a pricing comparison page.',
            priority: 0.8,
            category: 'competitive_response',
            effort_estimate: 'medium',
            impact_estimate: 'high',
            reasoning: 'Competitors have comparison assets.',
            evidence_items: [],
            status: 'proposed',
            status_updated_by_user_id: null,
            status_updated_at: null,
            created_at: '2026-06-04T12:05:00Z',
          },
        },
      ],
      removed: [
        {
          key: 'retire-old-faq',
          match_score: null,
          priority_delta: null,
          changes: [],
          base: {
            id: 'rec-removed',
            strategy_run_id: 'run-old',
            title: 'Retire old FAQ',
            description: 'Retire the old FAQ.',
            priority: 0.5,
            category: 'content_improvement',
            effort_estimate: 'medium',
            impact_estimate: 'medium',
            reasoning: 'No longer important.',
            evidence_items: [],
            status: 'proposed',
            status_updated_by_user_id: null,
            status_updated_at: null,
            created_at: '2026-06-03T12:05:00Z',
          },
          compare: null,
        },
      ],
      changed: [
        {
          key: 'refresh-comparison-page',
          match_score: 1,
          priority_delta: 0.16,
          changes: ['priority', 'impact_estimate'],
          base: null,
          compare: {
            id: 'rec-new',
            strategy_run_id: 'run-new',
            title: 'Refresh comparison page',
            description: 'Refresh the comparison page.',
            priority: 0.86,
            category: 'content_improvement',
            effort_estimate: 'medium',
            impact_estimate: 'high',
            reasoning: 'Supported by sitemap evidence.',
            evidence_items: [],
            status: 'proposed',
            status_updated_by_user_id: null,
            status_updated_at: null,
            created_at: '2026-06-04T12:05:00Z',
          },
        },
      ],
      unchanged: [],
    });
    mockStrategyExportCsv.mockResolvedValue({
      blob: new Blob(['Topic,Gap Type\nPricing,new_content\n'], { type: 'text/csv' }),
      filename: 'content-intelligence_gaps_proj-1.csv',
      sha256: null,
    });
  });

  it('renders strategy run comparison counts and deltas', async () => {
    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Run Comparison')).toBeInTheDocument();
    await waitFor(() => {
      expect(mockStrategyCompareRuns).toHaveBeenCalledWith('proj-1', 'run-old', 'run-new');
    });
    expect(screen.getByText('LLM path: openai gpt-4o-mini: succeeded')).toBeInTheDocument();
    expect(screen.getByText('Sitemap Competitive Analysis')).toBeInTheDocument();
    expect(screen.getByText('12 pages')).toBeInTheDocument();
    expect(screen.getByText('37 pages')).toBeInTheDocument();
    expect(screen.getByText('Owned Sitemap Sources')).toBeInTheDocument();
    expect(screen.getByText('Competitor Sitemap Sources')).toBeInTheDocument();
    expect(screen.getByText('sitemap:source:competitor:https-competitor-example')).toBeInTheDocument();
    expect(screen.getByText('83% metadata')).toBeInTheDocument();
    expect(screen.getByText('84% metadata')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'https://owner.example/sitemap.xml' })).toHaveAttribute(
      'href',
      'https://owner.example/sitemap.xml',
    );
    expect(screen.getByRole('link', { name: 'https://competitor.example/sitemap.xml' })).toHaveAttribute(
      'href',
      'https://competitor.example/sitemap.xml',
    );
    expect(screen.getByText('URL Type Gaps')).toBeInTheDocument();
    expect(screen.getAllByText('Comparison').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Pricing Comparison')).toBeInTheDocument();
    expect(screen.getByText('best csip alternatives', { exact: false })).toBeInTheDocument();
    expect(screen.getByText('Fresh 30d')).toBeInTheDocument();
    expect(screen.getByText(/latest seo fetched at is 45 days old/i)).toBeInTheDocument();
    expect(screen.getByText(/Sitemap signal audit: 4 sitemap gap signals \(URL type 1, sitemap intent 1, topic 1, query intent 1\)/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /pricing comparison guide/i })).toHaveAttribute(
      'href',
      'https://competitor.example/compare/pricing',
    );
    await userEvent.click(screen.getByText(/Why this recommendation\? \(5 sources\)/));
    expect(screen.getByRole('link', { name: /Owner vs competitor comparison query-intent sitemap coverage/i })).toHaveAttribute(
      'href',
      'https://competitor.example/compare/pricing',
    );
    expect(screen.getByTitle(/sitemap:query_intent:comparison/)).toBeInTheDocument();
    expect(screen.getAllByText('Build pricing comparison page').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Retire old FAQ')).toBeInTheDocument();
    expect(screen.getByText('priority, impact estimate')).toBeInTheDocument();
  });

  it('opens a linked strategy recommendation review from notification query state', async () => {
    nextNavigationState.searchParams = new URLSearchParams(
      'project_id=proj-1&strategy_run_id=run-new&recommendation_id=rec-new'
    );
    mockStrategyEvents.mockResolvedValue({
      events: [{
        id: 'event-linked-review',
        project_id: 'proj-1',
        recommendation_id: 'rec-new',
        actor_user_id: 'user_editor',
        event_type: 'comment',
        body: 'Linked review note from notification.',
        event_metadata: {},
        created_at: '2026-06-04T12:30:00Z',
      }],
      total: 1,
    });

    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByText((_content, element) => (
      element?.textContent === 'Showing linked recommendation rec-new'
    ))).toBeInTheDocument();
    await waitFor(() => {
      expect(mockStrategyList).toHaveBeenCalledWith('proj-1', {
        recommendationId: 'rec-new',
        strategyRunId: 'run-new',
      });
      expect(mockStrategyEvents).toHaveBeenCalledWith('proj-1', 'rec-new', 0, 25);
    });
    expect(await screen.findByText('Linked review note from notification.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /show all recommendations/i }));

    await waitFor(() => {
      expect(mockStrategyList).toHaveBeenCalledWith('proj-1', { strategyRunId: 'run-new' });
    });
  });

  it('shows a retryable project load failure instead of an empty strategy state', async () => {
    mockProjectsList.mockRejectedValueOnce(new ApiError('Project service unavailable', 503));

    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load projects');
    expect(screen.getByText('Project service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No strategy generated yet')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry projects/i }));

    expect(await screen.findByText('Run Comparison')).toBeInTheDocument();
  });

  it('shows a retryable recommendation load failure instead of no strategy guidance', async () => {
    mockStrategyList.mockRejectedValue(new ApiError('Strategy service unavailable', 503));

    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load strategy recommendations');
    expect(screen.getByText('Strategy service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No strategy generated yet')).not.toBeInTheDocument();
    const callsBeforeRetry = mockStrategyList.mock.calls.length;

    await userEvent.click(screen.getByRole('button', { name: /retry recommendations/i }));

    await waitFor(() => {
      expect(mockStrategyList.mock.calls.length).toBeGreaterThan(callsBeforeRetry);
    });
  });

  it('shows a retryable strategy run comparison failure', async () => {
    mockStrategyCompareRuns.mockRejectedValueOnce(new ApiError('Run comparison unavailable', 503));

    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Run Comparison')).toBeInTheDocument();
    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to compare strategy runs');
    expect(screen.getByText('Run comparison unavailable')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry comparison/i }));

    await waitFor(() => {
      expect(screen.getByText('Retire old FAQ')).toBeInTheDocument();
    });
  });

  it('shows a retryable review activity failure instead of no review activity', async () => {
    mockStrategyEvents
      .mockRejectedValueOnce(new ApiError('Review activity unavailable', 503))
      .mockResolvedValueOnce({ events: [], total: 0 });

    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Run Comparison')).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: /review/i })[0]);

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load review activity');
    expect(screen.getByText('Review activity unavailable')).toBeInTheDocument();
    expect(screen.queryByText('No review activity')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry review activity/i }));

    expect(await screen.findByText('No review activity')).toBeInTheDocument();
  });

  it('pages through older strategy recommendation review activity', async () => {
    const firstPageEvents = Array.from({ length: 25 }, (_, index) => ({
      id: `event-${index + 1}`,
      project_id: 'proj-1',
      recommendation_id: 'rec-new',
      actor_user_id: 'user_test_456',
      event_type: 'comment',
      body: `Recent review note ${index + 1}`,
      event_metadata: {},
      created_at: '2026-06-04T12:30:00Z',
    }));
    mockStrategyEvents.mockImplementation((_projectId: string, _recId: string, skip?: number) => Promise.resolve(
      skip === 25
        ? {
          events: [{
            id: 'event-26',
            project_id: 'proj-1',
            recommendation_id: 'rec-new',
            actor_user_id: 'user_editor',
            event_type: 'status_change',
            body: 'Approved for Q3.',
            event_metadata: { from: 'proposed', to: 'accepted' },
            created_at: '2026-06-03T12:30:00Z',
          }],
          total: 26,
        }
        : { events: firstPageEvents, total: 26 },
    ));

    render(<ReportsPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Run Comparison')).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: /review/i })[0]);

    expect(await screen.findByText('Showing 1-25 of 26 review items')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /older review activity/i }));

    expect(await screen.findByText('Proposed -> Accepted')).toBeInTheDocument();
    expect(screen.getByText('Approved for Q3.')).toBeInTheDocument();
    expect(screen.getByText('Showing 26-26 of 26 review items')).toBeInTheDocument();
    expect(mockStrategyEvents).toHaveBeenCalledWith('proj-1', 'rec-new', 25, 25);
  });

  it('exports CSV through the authenticated strategy API helper', async () => {
    const originalCreateObjectURL = URL.createObjectURL;
    const originalRevokeObjectURL = URL.revokeObjectURL;
    const createUrl = vi.fn(() => 'blob:csip-report');
    const revokeUrl = vi.fn();
    const clickAnchor = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createUrl });
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeUrl });
    try {
      render(<ReportsPage />, { wrapper: Wrapper });

      await screen.findByText('Run Comparison');
      await userEvent.click(screen.getByRole('button', { name: /export gaps csv/i }));

      await waitFor(() => {
        expect(mockStrategyExportCsv).toHaveBeenCalledWith('proj-1');
      });
      expect(createUrl).toHaveBeenCalled();
      expect(revokeUrl).toHaveBeenCalledWith('blob:csip-report');
    } finally {
      clickAnchor.mockRestore();
      Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: originalCreateObjectURL });
      Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: originalRevokeObjectURL });
    }
  });
});

// ---------------------------------------------------------------------------
// BillingPage
// ---------------------------------------------------------------------------

import BillingPage from '@/app/(dashboard)/settings/billing/page';

describe('BillingPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectsList.mockResolvedValue([
      { id: 'proj-disabled', name: 'Gateway Exempt Project' },
    ]);
    mockBillingGetStatus.mockImplementation((projectId?: string) => Promise.resolve(
      projectId === 'proj-disabled'
        ? {
            billing_enabled: false,
            billing_mode: 'disabled',
            configured_billing_mode: 'stripe',
            billing_scope: 'project',
            usage_scope: 'project',
            payment_gateway_enabled: false,
            project_id: 'proj-disabled',
            project_override: {
              billing_mode_override: 'disabled',
              billing_plan_override: null,
              notes: 'Board-approved exemption',
              updated_by_user_id: 'admin',
              updated_at: '2026-06-04T12:00:00Z',
            },
            plan: 'enterprise',
            limits: {
              max_projects: null,
              pages_per_month: null,
              api_calls_per_day: null,
            },
            usage: {
              api_calls_today: 0,
              pages_this_month: 0,
            },
            subscription: null,
          }
        : {
            billing_enabled: true,
            billing_mode: 'stripe',
            configured_billing_mode: 'stripe',
            billing_scope: 'organization',
            usage_scope: 'organization',
            payment_gateway_enabled: true,
            project_id: null,
            project_override: null,
            plan: 'free',
            limits: {
              max_projects: 1,
              pages_per_month: 500,
              api_calls_per_day: 100,
            },
            usage: {
              api_calls_today: 5,
              pages_this_month: 25,
            },
            subscription: null,
          },
    ));
  });

  it('switches to project-scoped billing status and hides checkout for gateway-exempt projects', async () => {
    render(<BillingPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Viewing organization billing')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /upgrade to pro/i })).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Billing scope'), 'proj-disabled');

    expect(await screen.findByText('Viewing project billing: Gateway Exempt Project')).toBeInTheDocument();
    expect(screen.getByText('Payment Gateway Disabled')).toBeInTheDocument();
    expect(screen.getByText('This project is exempt from checkout and portal billing.')).toBeInTheDocument();
    expect(screen.getByText('Override note: Board-approved exemption')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /upgrade to pro/i })).not.toBeInTheDocument();
    expect(mockBillingGetStatus).toHaveBeenCalledWith(undefined);
    expect(mockBillingGetStatus).toHaveBeenCalledWith('proj-disabled');
    expect(mockBillingCreateCheckout).not.toHaveBeenCalled();
  });

  it('surfaces billing status failures instead of self-hosted mode', async () => {
    mockBillingGetStatus.mockRejectedValueOnce(new ApiError('Billing service unavailable', 503));

    render(<BillingPage />, { wrapper: Wrapper });

    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load billing status');
    expect(screen.getByText('Billing service unavailable')).toBeInTheDocument();
    expect(screen.queryByText('Self-Hosted Mode')).not.toBeInTheDocument();
    expect(screen.queryByText('All features are unlimited. No billing required.')).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// AdminPage
// ---------------------------------------------------------------------------

import AdminPage from '@/app/(dashboard)/admin/page';

describe('AdminPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAdminGetOverview.mockResolvedValue({
      total_organizations: 1,
      total_projects: 0,
      plan_breakdown: { enterprise: 1 },
    });
    mockAdminGetDeploymentPosture.mockResolvedValue({
      profile: 'hetzner',
      ok: true,
      summary: { fail: 0, warn: 0, pass: 0 },
      sections: [
        {
          key: 'data',
          label: 'Data Durability',
          items: [
            {
              key: 'vectors',
              label: 'Vector store',
              value: 'PostgreSQL pgvector',
              status: 'ok',
              detail: null,
            },
            {
              key: 'remote_backup',
              label: 'Remote backup',
              value: 'configured',
              status: 'ok',
              detail: null,
            },
          ],
        },
        {
          key: 'billing',
          label: 'Billing',
          items: [
            {
              key: 'payment_gateway',
              label: 'Payment gateway',
              value: 'disabled',
              status: 'ok',
              detail: 'Stripe is only active when billing mode is stripe.',
            },
            {
              key: 'billing_redirect_origins',
              label: 'Stripe redirect origins',
              value: 'configured',
              status: 'ok',
              detail: 'Checkout and portal redirects are restricted to configured frontend origins.',
            },
          ],
        },
      ],
      findings: [],
    });
    mockAdminGetUsage.mockResolvedValue({
      period_month: '2026-06',
      period_day: '2026-06-05',
      metrics: { api_calls_per_day: 3 },
    });
    mockAdminGetAuditEvents.mockResolvedValue({
      events: [],
      total: 0,
    });
    mockAdminGetProjects.mockResolvedValue({ projects: [] });
    mockAdminGetProjectUsage.mockResolvedValue({ usage: [], totals_by_metric: {} });
    mockAdminGetProjectDocumentIntegrity.mockResolvedValue({
      project_id: 'proj-empty',
      project_name: 'Empty',
      org_id: 'org_customer_1',
      limit: 100,
      include_ok: false,
      include_orphans: true,
      healthy: true,
      summary: { checked: 0, ok: 0, missing: 0, corrupt: 0, error: 0, failed: 0, failed_retained_sources: 0, vector_missing: 0, vector_stale: 0, orphaned_storage_objects: 0, orphaned_temporary_files: 0, failed_source_cleanup_events: 0 },
      vector_scan_error: null,
      orphan_scan_error: null,
      orphaned_storage_objects: [],
      sources: [],
    });
    mockAdminGetOrganizations.mockResolvedValue({
      can_edit_entitlements: true,
      organizations: [
        {
          org_id: 'org_customer_1',
          project_count: 2,
          first_project: '2026-06-01T12:00:00Z',
          subscription: {
            plan: 'enterprise',
            status: 'active',
            billing_source: 'internal_contract',
            contract_label: 'MSA-2026',
            notes: 'Annual invoice',
          },
        },
      ],
    });
    mockAdminUpdateEntitlement.mockResolvedValue({
      org_id: 'org_customer_1',
      plan: 'pro',
      status: 'trialing',
      billing_source: 'internal_contract',
      contract_label: 'Pilot-2026',
      notes: 'Pilot rollout',
    });
    mockProjectsReindexDocument.mockResolvedValue({ page_id: 'page-1', chunks: 2 });
    mockAdminDeleteProjectDocumentStorageOrphan.mockResolvedValue({
      project_id: 'proj-integrity-1',
      org_id: 'org_customer_1',
      storage_backend: 'filesystem',
      storage_bucket: null,
      storage_key: 'document-sources/proj-integrity-1/orphan.txt',
      source_storage_deleted: true,
      audit_event_id: 'audit-orphan-delete',
    });
    mockAdminCleanupProjectDocumentStorageTemporaryOrphans.mockResolvedValue({
      project_id: 'proj-integrity-1',
      org_id: 'org_customer_1',
      storage_backend: 'filesystem',
      min_age_seconds: 3600,
      limit: 50,
      scanned: 2,
      eligible: 1,
      deleted: 1,
      already_missing: 0,
      skipped_recent: 1,
      skipped_referenced: 0,
      failed: 0,
      deleted_keys: ['document-sources/project/.source-orphan.txt.123.tmp'],
      already_missing_keys: [],
      skipped_recent_keys: ['document-sources/project/.recent-source.txt.123.tmp'],
      skipped_referenced_keys: [],
      errors: [],
      audit_event_id: 'audit-temp-cleanup',
    });
  });

  it('renders deployment posture for platform operators', async () => {
    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Deployment Posture')).toBeInTheDocument();
    expect(await screen.findByText('PostgreSQL pgvector')).toBeInTheDocument();
    expect(screen.getByText('Remote backup')).toBeInTheDocument();
    expect(screen.getByText('Stripe redirect origins')).toBeInTheDocument();
    expect(screen.getByText('Checkout and portal redirects are restricted to configured frontend origins.')).toBeInTheDocument();
    expect(screen.getByText('hetzner')).toBeInTheDocument();
    expect(screen.queryByText('sk-openai-secret')).not.toBeInTheDocument();
    expect(mockAdminGetDeploymentPosture).toHaveBeenCalled();
  });

  it('surfaces admin overview and usage failures instead of showing false zero metrics', async () => {
    mockAdminGetOverview.mockRejectedValueOnce(new ApiError('Admin overview unavailable', 503));
    mockAdminGetUsage.mockRejectedValueOnce(new ApiError('Usage service unavailable', 503));

    render(<AdminPage />, { wrapper: Wrapper });

    const overviewAlert = await screen.findByText('Unable to load admin overview');
    const usageAlert = await screen.findByText('Unable to load platform usage');
    expect(overviewAlert.closest('[role="alert"]')).toHaveTextContent('Admin overview unavailable');
    expect(usageAlert.closest('[role="alert"]')).toHaveTextContent('Usage service unavailable');
    expect(screen.getAllByText('Unknown').length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('shows a retryable deployment posture failure for operators', async () => {
    mockAdminGetDeploymentPosture.mockRejectedValueOnce(new ApiError('Deployment posture unavailable', 503));

    render(<AdminPage />, { wrapper: Wrapper });

    const alert = (await screen.findByText('Unable to load deployment posture')).closest('[role="alert"]');
    expect(alert).toHaveTextContent('Deployment posture unavailable');
    expect(screen.queryByText('Deployment posture could not be loaded.')).not.toBeInTheDocument();

    await userEvent.click(within(alert as HTMLElement).getByRole('button', { name: /retry/i }));

    expect(await screen.findByText('PostgreSQL pgvector')).toBeInTheDocument();
  });

  it('surfaces admin list failures instead of empty admin tables', async () => {
    mockAdminGetProjects.mockRejectedValueOnce(new ApiError('Projects unavailable', 503));
    mockAdminGetOrganizations.mockRejectedValueOnce(new ApiError('Organizations unavailable', 503));
    mockAdminGetAuditEvents.mockRejectedValueOnce(new ApiError('Audit service unavailable', 503));

    render(<AdminPage />, { wrapper: Wrapper });

    const projectsAlert = (await screen.findByText('Unable to load project billing overrides')).closest('[role="alert"]');
    const orgsAlert = (await screen.findByText('Unable to load organization entitlements')).closest('[role="alert"]');
    const auditAlert = (await screen.findByText('Unable to load audit events')).closest('[role="alert"]');
    expect(projectsAlert).toHaveTextContent('Projects unavailable');
    expect(orgsAlert).toHaveTextContent('Organizations unavailable');
    expect(auditAlert).toHaveTextContent('Audit service unavailable');
    expect(screen.queryByText('No projects found.')).not.toBeInTheDocument();
    expect(screen.queryByText('No organizations found.')).not.toBeInTheDocument();
    expect(screen.queryByText('No audit events recorded.')).not.toBeInTheDocument();
  });

  it('renders durable audit events for platform operators', async () => {
    mockAdminGetAuditEvents.mockResolvedValue({
      total: 8,
      events: [
        {
          id: 'audit-1',
          org_id: 'org_customer_1',
          project_id: 'project-deleted',
          actor_user_id: 'admin-user',
          event_type: 'project_delete_completed',
          event_metadata: {
            project_name: 'Deleted Project',
            deleted_vectors: 12,
            source_cleanup: { matched: 2, deleted: 2, missing: 0 },
          },
          created_at: '2026-06-05T12:30:00Z',
        },
        {
          id: 'audit-2',
          org_id: 'org_customer_1',
          project_id: 'project-active',
          actor_user_id: 'admin-user',
          event_type: 'project_member_updated',
          event_metadata: {
            project_name: 'Active Project',
            target_user_id: 'editor-user',
            role: 'editor',
          },
          created_at: '2026-06-05T12:00:00Z',
        },
        {
          id: 'audit-3',
          org_id: 'org_customer_1',
          project_id: 'project-active',
          actor_user_id: 'admin-user',
          event_type: 'project_domain_updated',
          event_metadata: {
            project_name: 'Active Project',
            domain_url: 'https://example.com/',
            sitemap_url: 'https://example.com/sitemap.xml',
            crawl_robots_policy: 'respect',
          },
          created_at: '2026-06-05T11:30:00Z',
        },
        {
          id: 'audit-4',
          org_id: 'org_customer_1',
          project_id: 'project-active',
          actor_user_id: 'admin-user',
          event_type: 'project_billing_override_updated',
          event_metadata: {
            project_name: 'Gateway Exempt Project',
            current: {
              billing_mode_override: 'disabled',
              billing_plan_override: 'enterprise',
              notes: 'Exempt pilot',
            },
          },
          created_at: '2026-06-05T11:00:00Z',
        },
        {
          id: 'audit-5',
          org_id: 'org_customer_1',
          project_id: null,
          actor_user_id: 'admin-user',
          event_type: 'organization_entitlement_updated',
          event_metadata: {
            target_org_id: 'org_customer_1',
            current: {
              plan: 'enterprise',
              status: 'active',
              contract_label: 'MSA-2026',
            },
          },
          created_at: '2026-06-05T10:30:00Z',
        },
        {
          id: 'audit-6',
          org_id: 'org_customer_1',
          project_id: 'project-active',
          actor_user_id: 'editor-user',
          event_type: 'strategy_recommendation_status_changed',
          event_metadata: {
            project_name: 'Active Project',
            recommendation_title: 'Refresh comparison page',
            review_event_type: 'status_change',
            previous: { status: 'proposed' },
            current: { status: 'accepted' },
          },
          created_at: '2026-06-05T10:00:00Z',
        },
        {
          id: 'audit-7',
          org_id: 'org_customer_1',
          project_id: 'project-active',
          actor_user_id: 'editor-user',
          event_type: 'gap_comment_added',
          event_metadata: {
            project_name: 'Active Project',
            gap_topic: 'link building strategies',
            gap_event_type: 'comment',
            assigned_to_user_id: 'user-alice',
            mentioned_user_ids: ['user-bob'],
          },
          created_at: '2026-06-05T09:30:00Z',
        },
        {
          id: 'audit-8',
          org_id: 'org_customer_1',
          project_id: 'project-active',
          actor_user_id: 'writer-user',
          event_type: 'rag_document_ingested',
          event_metadata: {
            title: 'Enterprise Migration Guide',
            url: 'https://example.com/guide',
            document_event_type: 'manual_url_ingest',
            source_label: 'https://example.com/guide',
            operation: 'created',
            chunks: 4,
          },
          created_at: '2026-06-05T09:00:00Z',
        },
      ],
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Audit Events')).toBeInTheDocument();
    expect(screen.getByText('Project Delete Completed')).toBeInTheDocument();
    expect(screen.getByText('project-deleted')).toBeInTheDocument();
    expect(screen.getAllByText('admin-user').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Deleted Project/)).toBeInTheDocument();
    expect(screen.getByText(/12 vectors/)).toBeInTheDocument();
    expect(screen.getByText(/2\/2 sources/)).toBeInTheDocument();
    expect(screen.getByText('Project Member Updated')).toBeInTheDocument();
    expect(screen.getByText(/user editor-user/)).toBeInTheDocument();
    expect(screen.getByText(/role editor/)).toBeInTheDocument();
    expect(screen.getByText('Project Domain Updated')).toBeInTheDocument();
    expect(screen.getByText(/domain https:\/\/example\.com\//)).toBeInTheDocument();
    expect(screen.getByText(/sitemap https:\/\/example\.com\/sitemap\.xml/)).toBeInTheDocument();
    expect(screen.getByText('Project Billing Override Updated')).toBeInTheDocument();
    expect(screen.getByText(/Gateway Exempt Project/)).toBeInTheDocument();
    expect(screen.getByText(/billing disabled/)).toBeInTheDocument();
    expect(screen.getAllByText(/plan enterprise/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Organization Entitlement Updated')).toBeInTheDocument();
    expect(screen.getByText(/org org_customer_1/)).toBeInTheDocument();
    expect(screen.getByText(/status active/)).toBeInTheDocument();
    expect(screen.getByText(/MSA-2026/)).toBeInTheDocument();
    expect(screen.getByText('Strategy Recommendation Status Changed')).toBeInTheDocument();
    expect(screen.getByText(/recommendation Refresh comparison page/)).toBeInTheDocument();
    expect(screen.getByText(/review status change/)).toBeInTheDocument();
    expect(screen.getByText(/status proposed to accepted/)).toBeInTheDocument();
    expect(screen.getByText('Gap Comment Added')).toBeInTheDocument();
    expect(screen.getByText(/gap link building strategies/)).toBeInTheDocument();
    expect(screen.getByText(/gap event comment/)).toBeInTheDocument();
    expect(screen.getByText(/assigned user-alice/)).toBeInTheDocument();
    expect(screen.getByText(/1 mention/)).toBeInTheDocument();
    expect(screen.getByText('Rag Document Ingested')).toBeInTheDocument();
    expect(screen.getByText(/document Enterprise Migration Guide/)).toBeInTheDocument();
    expect(screen.getByText(/ingest manual url ingest/)).toBeInTheDocument();
    expect(screen.getByText(/source https:\/\/example\.com\/guide/)).toBeInTheDocument();
    expect(screen.getByText(/operation created/)).toBeInTheDocument();
    expect(screen.getByText(/4 chunks/)).toBeInTheDocument();
    expect(mockAdminGetAuditEvents).toHaveBeenCalledWith({ limit: 10 });
  });

  it('renders all actionable deployment posture findings', async () => {
    mockAdminGetDeploymentPosture.mockResolvedValue({
      profile: 'hetzner',
      ok: false,
      summary: { fail: 7, warn: 0, pass: 0 },
      sections: [],
      findings: Array.from({ length: 7 }, (_, index) => ({
        level: 'fail',
        code: `finding.${index + 1}`,
        message: `Deployment blocker ${index + 1}`,
        detail: index === 6 ? 'Do not hide later production blockers.' : null,
      })),
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Deployment blocker 1')).toBeInTheDocument();
    expect(screen.getByText('Deployment blocker 7')).toBeInTheDocument();
    expect(screen.getByText('Do not hide later production blockers.')).toBeInTheDocument();
  });

  it('keeps entitlements read only when contract billing is disabled', async () => {
    mockAdminGetOrganizations.mockResolvedValueOnce({
      can_edit_entitlements: false,
      organizations: [{ org_id: 'private', project_count: 1, subscription: null }],
    });
    render(<AdminPage />, { wrapper: Wrapper });
    expect(await screen.findByText(/Editing requires internal contract billing/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Save entitlement for private')).not.toBeInTheDocument();
  });

  it('updates organization internal-contract entitlements', async () => {
    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Organization Entitlements')).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Entitlement plan for org_customer_1'), 'pro');
    await userEvent.selectOptions(screen.getByLabelText('Entitlement status for org_customer_1'), 'trialing');
    await userEvent.clear(screen.getByLabelText('Contract label for org_customer_1'));
    await userEvent.type(screen.getByLabelText('Contract label for org_customer_1'), 'Pilot-2026');
    await userEvent.clear(screen.getByLabelText('Entitlement notes for org_customer_1'));
    await userEvent.type(screen.getByLabelText('Entitlement notes for org_customer_1'), 'Pilot rollout');
    await userEvent.click(screen.getByLabelText('Save entitlement for org_customer_1'));

    await waitFor(() => {
      expect(mockAdminUpdateEntitlement).toHaveBeenCalledWith('org_customer_1', {
        plan: 'pro',
        status: 'trialing',
        contract_label: 'Pilot-2026',
        notes: 'Pilot rollout',
      });
    });
  });

  it('clears stale project plan overrides when billing is disabled', async () => {
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-disabled',
          name: 'Gateway Exempt Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'disabled',
          billing_scope: 'project',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'disabled',
          billing_plan_override: 'enterprise',
          billing_override_notes: 'Board-approved exemption',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 0,
            pages_this_month: 0,
          },
        },
      ],
    });
    mockAdminUpdateProjectBillingOverride.mockResolvedValue({
      project_id: 'proj-disabled',
      org_id: 'org_customer_1',
      billing_mode_override: 'disabled',
      billing_plan_override: null,
      notes: 'Board-approved exemption',
      updated_by_user_id: 'admin',
      updated_at: '2026-06-04T12:30:00Z',
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Gateway Exempt Project')).toBeInTheDocument();
    const planSelect = screen.getByLabelText('Billing plan override for Gateway Exempt Project');
    expect(planSelect).toBeDisabled();
    expect(planSelect).toHaveValue('inherit');

    await userEvent.click(screen.getByLabelText('Save billing override for Gateway Exempt Project'));

    await waitFor(() => {
      expect(mockAdminUpdateProjectBillingOverride).toHaveBeenCalledWith('proj-disabled', {
        billing_mode_override: 'disabled',
        billing_plan_override: null,
        notes: 'Board-approved exemption',
      });
    });
  });

  it('blocks saving Stripe project overrides when deployment billing is not Stripe', async () => {
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-legacy-stripe',
          name: 'Legacy Stripe Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'internal_contract',
          configured_billing_mode: 'internal_contract',
          billing_scope: 'organization',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'stripe',
          billing_plan_override: 'pro',
          billing_override_notes: 'Legacy override from SaaS migration',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 0,
            pages_this_month: 0,
          },
        },
      ],
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Legacy Stripe Project')).toBeInTheDocument();
    expect(screen.getByText('Stripe override requires global SaaS billing mode.')).toBeInTheDocument();
    const saveButton = screen.getByLabelText('Save billing override for Legacy Stripe Project');
    expect(saveButton).toBeDisabled();
    expect(screen.getByRole('option', { name: 'Stripe (SaaS only)' })).toBeDisabled();
    expect(mockAdminUpdateProjectBillingOverride).not.toHaveBeenCalled();
  });

  it('loads project usage drill-down rows on demand', async () => {
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-usage-1',
          name: 'Usage Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'internal_contract',
          billing_scope: 'project',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'internal_contract',
          billing_plan_override: 'enterprise',
          billing_override_notes: 'Annual contract',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 7,
            pages_this_month: 42,
          },
        },
      ],
    });
    mockAdminGetProjectUsage.mockResolvedValue({
      project_id: 'proj-usage-1',
      project_name: 'Usage Project',
      org_id: 'org_customer_1',
      limit: 24,
      usage: [
        {
          metric: 'pages_per_month',
          period: '2026-06',
          count: 42,
          updated_at: '2026-06-04T12:00:00Z',
        },
      ],
      totals_by_metric: { pages_per_month: 42 },
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Usage Project')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Toggle usage details for Usage Project'));

    expect(await screen.findByText('pages per month')).toBeInTheDocument();
    expect(screen.getByText('2026-06')).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(mockAdminGetProjectUsage).toHaveBeenCalledWith('proj-usage-1');
  });

  it('runs document source integrity checks from project rows', async () => {
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-integrity-1',
          name: 'Integrity Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'internal_contract',
          billing_scope: 'project',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'internal_contract',
          billing_plan_override: 'enterprise',
          billing_override_notes: 'Annual contract',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 7,
            pages_this_month: 42,
          },
        },
      ],
    });
    mockAdminGetProjectDocumentIntegrity.mockResolvedValue({
      project_id: 'proj-integrity-1',
      project_name: 'Integrity Project',
      org_id: 'org_customer_1',
      limit: 100,
      include_ok: false,
      include_orphans: true,
      healthy: false,
      summary: { checked: 2, ok: 1, missing: 1, corrupt: 0, error: 0, failed: 3, failed_retained_sources: 1, vector_missing: 0, vector_stale: 0, orphaned_storage_objects: 1, orphaned_temporary_files: 1, failed_source_cleanup_events: 1 },
      vector_scan_error: null,
      orphan_scan_error: null,
      sources_truncated: true,
      orphaned_storage_objects_truncated: true,
      orphaned_storage_objects: [
        {
          storage_backend: 'filesystem',
          storage_bucket: null,
          storage_key: 'document-sources/project/.source-orphan.txt.123.tmp',
          byte_size: 4,
          last_modified: null,
          status: 'orphaned_temporary_file',
        },
      ],
      sources: [
        {
          document_source_id: 'source-missing',
          page_id: 'page-1',
          filename: 'brief.pdf',
          source_label: 'brief.pdf',
          created_by_user_id: 'user-editor',
          source_created_at: '2026-06-05T10:00:00Z',
          updated_by_user_id: 'user-editor',
          source_updated_at: '2026-06-05T10:00:00Z',
          vector_chunk_count: 3,
          vector_last_indexed_at: null,
          vector_status: 'ok',
          storage_backend: 'filesystem',
          storage_bucket: null,
          storage_key: 'document-sources/project/source.pdf',
          expected_byte_size: 2048,
          actual_byte_size: null,
          expected_sha256: 'abc',
          actual_sha256: null,
          status: 'missing',
          error: 'Stored document file is missing',
          repairable: false,
          repair_action: null,
          repair_endpoint: null,
        },
      ],
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Integrity Project')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Run document integrity check for Integrity Project'));

    expect(await screen.findByText('Source issues found')).toBeInTheDocument();
    expect(screen.getByText(/1 affected sources, 3 failed checks/)).toBeInTheDocument();
    expect(screen.getByText('brief.pdf')).toBeInTheDocument();
    expect(screen.getByText('Source supplied by user-editor')).toBeInTheDocument();
    expect(screen.getByText(/Source added .*2026/)).toBeInTheDocument();
    expect(screen.getByText('3 chunks')).toBeInTheDocument();
    expect(screen.getByText('Stored document file is missing')).toBeInTheDocument();
    expect(screen.getByText(/Returned rows capped at 100/)).toBeInTheDocument();
    expect(screen.getByText(/Source issue rows are truncated/)).toBeInTheDocument();
    expect(screen.getByText(/Storage orphan rows are truncated/)).toBeInTheDocument();
    expect(screen.getByText('document-sources/project/.source-orphan.txt.123.tmp')).toBeInTheDocument();
    expect(screen.getByText(/1 cleanup retries pending/)).toBeInTheDocument();
    expect(mockAdminGetProjectDocumentIntegrity).toHaveBeenCalledWith('proj-integrity-1');
  });

  it('deletes orphaned retained-source objects from integrity rows', async () => {
    const orphan = {
      storage_backend: 'filesystem',
      storage_bucket: null,
      storage_key: 'document-sources/proj-integrity-1/orphan.txt',
      byte_size: 12,
      last_modified: null,
      status: 'orphaned',
    };
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-integrity-1',
          name: 'Integrity Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'internal_contract',
          billing_scope: 'project',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'internal_contract',
          billing_plan_override: 'enterprise',
          billing_override_notes: 'Annual contract',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 7,
            pages_this_month: 42,
          },
        },
      ],
    });
    mockAdminGetProjectDocumentIntegrity.mockResolvedValue({
      project_id: 'proj-integrity-1',
      project_name: 'Integrity Project',
      org_id: 'org_customer_1',
      limit: 100,
      include_ok: false,
      include_orphans: true,
      healthy: false,
      summary: {
        checked: 0,
        ok: 0,
        missing: 0,
        corrupt: 0,
        error: 0,
        failed: 1,
        failed_retained_sources: 0,
        vector_missing: 0,
        vector_stale: 0,
        orphaned_storage_objects: 1,
        orphaned_temporary_files: 0,
        failed_source_cleanup_events: 0,
      },
      vector_scan_error: null,
      orphan_scan_error: null,
      orphaned_storage_objects: [orphan],
      sources: [],
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Integrity Project')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Run document integrity check for Integrity Project'));
    await userEvent.click(await screen.findByLabelText(`Delete storage orphan ${orphan.storage_key}`));

    await waitFor(() => {
      expect(mockAdminDeleteProjectDocumentStorageOrphan).toHaveBeenCalledWith('proj-integrity-1', orphan);
    });
    expect(mockToastSuccess).toHaveBeenCalledWith('Storage orphan deleted');
    await waitFor(() => {
      expect(mockAdminGetProjectDocumentIntegrity).toHaveBeenCalledTimes(2);
    });
  });

  it('cleans stale temporary storage files from integrity summary', async () => {
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-integrity-1',
          name: 'Integrity Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'internal_contract',
          billing_scope: 'project',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'internal_contract',
          billing_plan_override: 'enterprise',
          billing_override_notes: 'Annual contract',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 7,
            pages_this_month: 42,
          },
        },
      ],
    });
    mockAdminGetProjectDocumentIntegrity.mockResolvedValue({
      project_id: 'proj-integrity-1',
      project_name: 'Integrity Project',
      org_id: 'org_customer_1',
      limit: 100,
      include_ok: false,
      include_orphans: true,
      healthy: false,
      summary: {
        checked: 0,
        ok: 0,
        missing: 0,
        corrupt: 0,
        error: 0,
        failed: 1,
        failed_retained_sources: 0,
        vector_missing: 0,
        vector_stale: 0,
        orphaned_storage_objects: 1,
        orphaned_temporary_files: 1,
        failed_source_cleanup_events: 0,
      },
      vector_scan_error: null,
      orphan_scan_error: null,
      orphaned_storage_objects: [
        {
          storage_backend: 'filesystem',
          storage_bucket: null,
          storage_key: 'document-sources/project/.source-orphan.txt.123.tmp',
          byte_size: 4,
          last_modified: null,
          status: 'orphaned_temporary_file',
        },
      ],
      sources: [],
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Integrity Project')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Run document integrity check for Integrity Project'));
    expect(
      screen.queryByLabelText('Delete storage orphan document-sources/project/.source-orphan.txt.123.tmp'),
    ).not.toBeInTheDocument();
    await userEvent.click(await screen.findByLabelText('Clean stale temporary storage files for Integrity Project'));

    await waitFor(() => {
      expect(mockAdminCleanupProjectDocumentStorageTemporaryOrphans).toHaveBeenCalledWith('proj-integrity-1');
    });
    expect(mockToastSuccess).toHaveBeenCalledWith('Temporary files cleaned: 1');
    await waitFor(() => {
      expect(mockAdminGetProjectDocumentIntegrity).toHaveBeenCalledTimes(2);
    });
  });

  it('repairs vector drift from document integrity rows', async () => {
    mockAdminGetProjects.mockResolvedValue({
      projects: [
        {
          id: 'proj-integrity-1',
          name: 'Integrity Project',
          org_id: 'org_customer_1',
          created_at: '2026-06-01T12:00:00Z',
          billing_mode: 'internal_contract',
          billing_scope: 'project',
          payment_gateway_enabled: false,
          plan: 'enterprise',
          billing_mode_override: 'internal_contract',
          billing_plan_override: 'enterprise',
          billing_override_notes: 'Annual contract',
          billing_override_updated_by_user_id: 'admin',
          billing_override_updated_at: '2026-06-04T12:00:00Z',
          usage: {
            api_calls_today: 7,
            pages_this_month: 42,
          },
        },
      ],
    });
    mockAdminGetProjectDocumentIntegrity.mockResolvedValue({
      project_id: 'proj-integrity-1',
      project_name: 'Integrity Project',
      org_id: 'org_customer_1',
      limit: 100,
      include_ok: false,
      include_orphans: true,
      healthy: false,
      summary: {
        checked: 1,
        ok: 1,
        missing: 0,
        corrupt: 0,
        error: 0,
        failed: 1,
        failed_retained_sources: 1,
        vector_missing: 1,
        vector_stale: 0,
        orphaned_storage_objects: 0,
        orphaned_temporary_files: 0,
        failed_source_cleanup_events: 0,
      },
      vector_scan_error: null,
      orphan_scan_error: null,
      orphaned_storage_objects: [],
      sources: [
        {
          document_source_id: 'source-vectorless',
          page_id: 'page-vectorless',
          filename: 'brief.pdf',
          source_label: 'brief.pdf',
          created_by_user_id: 'user-editor',
          source_created_at: '2026-06-05T10:00:00Z',
          updated_by_user_id: 'user-reviewer',
          source_updated_at: '2026-06-06T11:30:00Z',
          vector_chunk_count: 0,
          vector_last_indexed_at: null,
          vector_status: 'missing',
          storage_backend: 'filesystem',
          storage_bucket: null,
          storage_key: 'document-sources/project/source.pdf',
          expected_byte_size: 2048,
          actual_byte_size: 2048,
          expected_sha256: 'abc',
          actual_sha256: 'abc',
          status: 'ok',
          error: null,
          repairable: true,
          repair_action: 'reindex',
          repair_endpoint: '/api/v1/ingest/proj-integrity-1/documents/page-vectorless/reindex',
        },
      ],
    });

    render(<AdminPage />, { wrapper: Wrapper });

    expect(await screen.findByText('Integrity Project')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Run document integrity check for Integrity Project'));

    expect(await screen.findByText(/missing vectors/)).toBeInTheDocument();
    expect(screen.getByText(/Source refreshed by user-reviewer/)).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Reindex brief.pdf'));

    await waitFor(() => {
      expect(mockProjectsReindexDocument).toHaveBeenCalledWith('proj-integrity-1', 'page-vectorless');
    });
    expect(mockToastSuccess).toHaveBeenCalledWith('Document reindexed');
  });
});
