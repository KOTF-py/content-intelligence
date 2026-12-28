import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { ClerkProvider, SignInButton, SignUpButton, Show, UserButton } from '@clerk/nextjs';
import './poppins.css';
import './globals.css';
import { LocalWorkspace } from '@/components/LocalWorkspace';
import { ClerkAppProviders } from '@/components/providers/ClerkAppProviders';

export const metadata: Metadata = {
  title: 'Content Intelligence | Scabera',
  description: 'Review search queries, find gaps in your pages and prepare a content brief with Scabera.',
  icons: { icon: '/scabera.png' },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  if (process.env.NEXT_PUBLIC_CSIP_AUTH === 'local') {
    return <html lang="en"><body className="font-sans bg-csip-bg text-csip-text">
      <LocalWorkspace>{children}</LocalWorkspace>
    </body></html>;
  }
  return (
    <html lang="en">
      <body className="flex h-dvh flex-col font-sans bg-csip-bg text-csip-text">
        <ClerkProvider>
          <header className="shrink-0 flex items-center justify-end gap-3 border-b border-sage-200 bg-white px-6 py-3">
            <Show when="signed-out">
              <SignInButton mode="modal" />
              <SignUpButton mode="modal" />
            </Show>
            <Show when="signed-in">
              <UserButton />
            </Show>
          </header>
          <ClerkAppProviders>{children}</ClerkAppProviders>
        </ClerkProvider>
      </body>
    </html>
  );
}
