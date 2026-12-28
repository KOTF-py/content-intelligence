import { Suspense } from 'react';
import { Sidebar } from '@/components/layout/Sidebar';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { NotificationBell } from '@/components/layout/NotificationBell';

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-0 h-dvh flex-col overflow-hidden md:flex-row">
      <Sidebar notifications={<NotificationBell />} />
      <main className="relative min-h-0 min-w-0 flex-1 overflow-y-auto bg-csip-bg">
        <div className="mx-auto max-w-7xl p-4 sm:p-6 lg:p-8">
          <ErrorBoundary><Suspense fallback={<p role="status">Loading...</p>}>{children}</Suspense></ErrorBoundary>
        </div>
      </main>
    </div>
  );
}
