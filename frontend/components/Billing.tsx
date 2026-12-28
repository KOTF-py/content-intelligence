'use client';

import { useQuery, useMutation } from '@tanstack/react-query';
import { billingApi } from '@/lib/api/billing';
import { projectsApi } from '@/lib/api/projects';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { Loader2, ArrowUpRight, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';
import { useState } from 'react';

function UsageBar({ label, current, limit }: { label: string; current: number; limit: number | null }) {
  if (limit === null) return (
    <div className="flex justify-between items-center py-2">
      <span className="text-sm text-gray-600">{label}</span>
      <span className="text-sm font-medium text-sage-700">{current.toLocaleString()} · Unlimited</span>
    </div>
  );
  const pct = limit > 0 ? Math.min((current / limit) * 100, 100) : 0;
  const isNearLimit = pct > 80;
  return (
    <div className="py-2">
      <div className="flex justify-between text-sm mb-1">
        <span className="text-gray-600">{label}</span>
        <span className={`font-medium ${isNearLimit ? 'text-amber-600' : 'text-gray-900'}`}>
          {current.toLocaleString()} / {limit.toLocaleString()}
        </span>
      </div>
      <div className="w-full bg-gray-200 rounded-full h-2" aria-hidden>
        <div
          className={`h-2 rounded-full transition-all ${isNearLimit ? 'bg-amber-500' : 'bg-sage-500'}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

export default function BillingPage() {
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const {
    data: projects = [],
    isFetching: isFetchingProjects,
    isError: isProjectsError,
    error: projectsError,
    refetch: refetchProjects,
  } = useQuery({
    queryKey: ['projects'],
    queryFn: projectsApi.list,
  });

  const {
    data,
    isLoading,
    isFetching: isFetchingBilling,
    isError: isBillingError,
    error: billingError,
    refetch: refetchBilling,
  } = useQuery({
    queryKey: ['billing-status', selectedProjectId || 'organization'],
    queryFn: () => billingApi.getStatus(selectedProjectId || undefined),
  });

  const checkoutMutation = useMutation({
    mutationFn: (plan: string) => billingApi.createCheckout(plan, selectedProjectId || undefined),
    onSuccess: (data) => {
      window.location.href = data.checkout_url;
    },
    onError: () => toast.error('Failed to create checkout session'),
  });

  const portalMutation = useMutation({
    mutationFn: () => billingApi.createPortal(selectedProjectId || undefined),
    onSuccess: (data) => {
      window.location.href = data.portal_url;
    },
    onError: () => toast.error('Failed to open billing portal'),
  });

  const selectedProject = projects.find((project) => project.id === selectedProjectId);
  const scopeHeader = (
    <div className="settings-heading">
      <div>
        {process.env.NEXT_PUBLIC_CSIP_AUTH !== 'local' && <h1 className="text-2xl font-bold text-csip-text">Billing</h1>}
        {process.env.NEXT_PUBLIC_CSIP_AUTH === 'local' ? <h2>Billing scope</h2> : <p className="mt-1 text-sm text-gray-500">
          {selectedProject
            ? `Viewing project billing: ${selectedProject.name}`
            : 'Viewing organization billing'}
        </p>}
      </div>
      {!isProjectsError && projects.length > 0 && (
        <select
          value={selectedProjectId}
          onChange={(event) => setSelectedProjectId(event.target.value)}
          className="ci-control min-w-0 max-w-full sm:w-56"
          aria-label="Billing scope"
        >
          <option value="">Organization</option>
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
      )}
    </div>
  );

  if (isLoading) {
    return (
      <div className="flex justify-center py-20">
        <Loader2 className="w-8 h-8 animate-spin text-sage-500" />
      </div>
    );
  }

  if (isBillingError || !data) {
    return (
      <div className="space-y-6">
        {scopeHeader}
        {isProjectsError && (
          <QueryErrorAlert
            title="Unable to load project billing scopes"
            error={projectsError}
            onRetry={() => { void refetchProjects(); }}
            retryLabel="Retry projects"
            isRetrying={isFetchingProjects}
          />
        )}
        <QueryErrorAlert
          title="Unable to load billing status"
          error={billingError}
          onRetry={() => { void refetchBilling(); }}
          retryLabel="Retry billing"
          isRetrying={isFetchingBilling}
        />
      </div>
    );
  }

  if (!data.billing_enabled) {
    const isProjectScoped = data?.billing_scope === 'project';
    return (
      <div className="space-y-6">
        {scopeHeader}
        {isProjectsError && (
          <QueryErrorAlert
            title="Unable to load project billing scopes"
            error={projectsError}
            onRetry={() => { void refetchProjects(); }}
            retryLabel="Retry projects"
            isRetrying={isFetchingProjects}
          />
        )}
        <div className="ci-panel settings-form">
          <h2 className="text-lg font-semibold mb-2">
            {isProjectScoped ? 'Payment Gateway Disabled' : 'Self-hosted installation'}
          </h2>
          <p className="text-gray-500">
            {isProjectScoped
              ? 'This project is exempt from checkout and portal billing.'
              : 'Billing is off for this installation. External providers may still charge for API usage.'}
          </p>
          {data?.project_override?.notes && (
            <p className="mt-3 text-sm text-sage-700">Override note: {data.project_override.notes}</p>
          )}
        </div>
      </div>
    );
  }

  const plan = data.plan;
  const isPaid = plan === 'pro' || plan === 'enterprise';
  const paymentGatewayEnabled = data.payment_gateway_enabled;

  return (
    <div className="space-y-6">
      {scopeHeader}
      {isProjectsError && (
        <QueryErrorAlert
          title="Unable to load project billing scopes"
          error={projectsError}
          onRetry={() => { void refetchProjects(); }}
          retryLabel="Retry projects"
          isRetrying={isFetchingProjects}
        />
      )}

      {/* Current plan */}
      <div className="ci-panel settings-form">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <h2 className="text-lg font-semibold">Current plan</h2>
          </div>
          <span className={`px-3 py-1 rounded-full text-sm font-medium ${
            plan === 'enterprise' ? 'bg-purple-100 text-purple-700'
              : plan === 'pro' ? 'bg-sage-100 text-sage-700'
              : 'bg-gray-100 text-gray-700'
          }`}>
            {plan.charAt(0).toUpperCase() + plan.slice(1)}
          </span>
        </div>

        <div className="mb-4 flex flex-wrap gap-2 text-xs">
          <span className="rounded-full bg-sage-50 px-2.5 py-1 font-medium text-sage-700">
            {data.billing_scope === 'project' ? 'Project scoped' : 'Organization scoped'}
          </span>
          <span className="rounded-full bg-gray-100 px-2.5 py-1 font-medium text-gray-700">
            {data.billing_mode.replace('_', ' ')}
          </span>
          {!paymentGatewayEnabled && (
            <span className="rounded-full bg-amber-100 px-2.5 py-1 font-medium text-amber-700">
              No payment gateway
            </span>
          )}
        </div>

        {data.subscription?.cancel_at_period_end && (
          <div className="flex items-center gap-2 p-3 bg-amber-50 border border-amber-200 rounded-lg mb-4">
            <AlertTriangle className="w-4 h-4 text-amber-600" />
            <span className="text-sm text-amber-700">
              Your plan will downgrade to Free on {new Date(data.subscription.current_period_end!).toLocaleDateString()}
            </span>
          </div>
        )}

        {!paymentGatewayEnabled ? (
          <div className="p-3 bg-sage-50 border border-sage-200 rounded-lg">
            <p className="text-sm font-medium text-sage-800">
              {data.billing_mode === 'internal_contract' ? 'Internal contract' : 'Payment gateway disabled'}
            </p>
            <p className="text-xs text-sage-700 mt-1">
              {data.subscription?.contract_label || 'Plan and entitlements are managed by the platform operator.'}
            </p>
            {data.project_override?.notes && (
              <p className="text-xs text-sage-700 mt-1">
                Override note: {data.project_override.notes}
              </p>
            )}
          </div>
        ) : isPaid ? (
          <button
            onClick={() => portalMutation.mutate()}
            disabled={portalMutation.isPending}
            className="ci-primary"
          >
            {portalMutation.isPending ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowUpRight className="w-4 h-4" />}
            Manage Subscription
          </button>
        ) : (
          <button
            onClick={() => checkoutMutation.mutate('pro')}
            disabled={checkoutMutation.isPending}
            className="ci-primary"
          >
            {checkoutMutation.isPending ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowUpRight className="w-4 h-4" />}
            Upgrade to Pro · $29/month
          </button>
        )}
      </div>

      {/* Usage */}
      <div className="ci-panel settings-form">
        <h2 className="text-lg font-semibold mb-4">Usage</h2>
        <UsageBar label="API calls today" current={data.usage.api_calls_today} limit={data.limits.api_calls_per_day} />
        <UsageBar label="Pages crawled this month" current={data.usage.pages_this_month} limit={data.limits.pages_per_month} />
        <div className="flex items-center justify-between py-2 text-sm">
          <span className="text-gray-600">Project limit</span>
          <span className="font-medium">{data.limits.max_projects?.toLocaleString() ?? 'Unlimited'}</span>
        </div>
      </div>
    </div>
  );
}
