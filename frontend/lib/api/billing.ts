import { api } from './client';

export interface BillingStatus {
  billing_enabled: boolean;
  billing_mode: 'disabled' | 'stripe' | 'internal_contract';
  configured_billing_mode: 'disabled' | 'stripe' | 'internal_contract';
  billing_scope: 'organization' | 'project';
  usage_scope: 'organization' | 'project';
  payment_gateway_enabled: boolean;
  project_id: string | null;
  project_override: {
    billing_mode_override: 'disabled' | 'stripe' | 'internal_contract';
    billing_plan_override: 'free' | 'pro' | 'enterprise' | null;
    notes: string | null;
    updated_by_user_id: string | null;
    updated_at: string | null;
  } | null;
  plan: string;
  limits: {
    max_projects: number | null;
    pages_per_month: number | null;
    api_calls_per_day: number | null;
  };
  usage: {
    api_calls_today: number;
    pages_this_month: number;
  };
  subscription: {
    status: string;
    billing_source: string;
    contract_label: string | null;
    current_period_end: string | null;
    cancel_at_period_end: boolean;
  } | null;
}

export const billingApi = {
  getStatus: (projectId?: string) =>
    api.get<BillingStatus>(
      projectId ? `/api/v1/billing/status?project_id=${encodeURIComponent(projectId)}` : '/api/v1/billing/status'
    ),
  createCheckout: (plan: string, projectId?: string) =>
    api.post<{ checkout_url: string }>('/api/v1/billing/checkout', {
      plan,
      success_url: `${window.location.origin}/settings/billing?upgraded=true`,
      cancel_url: `${window.location.origin}/settings/billing`,
      project_id: projectId,
    }),
  createPortal: (projectId?: string) =>
    api.post<{ portal_url: string }>('/api/v1/billing/portal', {
      return_url: `${window.location.origin}/settings/billing`,
      project_id: projectId,
    }),
};
