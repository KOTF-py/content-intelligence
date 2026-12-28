'use client';

import { AlertTriangle, RefreshCw } from 'lucide-react';

function readableError(error: unknown) {
  return error instanceof Error && error.message ? error.message : 'Unexpected error';
}

export function QueryErrorAlert({
  title,
  error,
  onRetry,
  retryLabel = 'Retry',
  isRetrying = false,
  className = '',
}: {
  title: string;
  error: unknown;
  onRetry?: () => void;
  retryLabel?: string;
  isRetrying?: boolean;
  className?: string;
}) {
  return (
    <div role="alert" className={`rounded-lg border border-red-200 bg-red-50 p-4 ${className}`}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 gap-3">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-red-600" />
          <div className="min-w-0">
            <p className="text-sm font-semibold text-red-900">{title}</p>
            <p className="mt-1 break-words text-xs text-red-700">{readableError(error)}</p>
          </div>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            disabled={isRetrying}
            className="inline-flex items-center justify-center gap-1.5 rounded-md border border-red-200 bg-white px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${isRetrying ? 'animate-spin' : ''}`} />
            {retryLabel}
          </button>
        )}
      </div>
    </div>
  );
}
