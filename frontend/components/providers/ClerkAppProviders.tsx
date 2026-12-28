'use client';

import { useEffect, useState } from 'react';
import { useAuth } from '@clerk/nextjs';

import { Providers } from '@/components/providers/Providers';
import { clearAuthTokenGetter, registerAuthTokenGetter } from '@/lib/auth/token-store';

export function ClerkAppProviders({ children }: { children: React.ReactNode }) {
  const { getToken, isLoaded, isSignedIn } = useAuth();
  const [authBridgeReady, setAuthBridgeReady] = useState(false);

  useEffect(() => {
    clearAuthTokenGetter();
    setAuthBridgeReady(false);

    if (!isLoaded) return;

    if (!isSignedIn) {
      setAuthBridgeReady(true);
      return;
    }

    registerAuthTokenGetter(async () => getToken());
    setAuthBridgeReady(true);

    return () => {
      clearAuthTokenGetter();
    };
  }, [getToken, isLoaded, isSignedIn]);

  const shouldHoldChildren = !isLoaded || (isSignedIn && !authBridgeReady);

  return (
    <Providers>
      {shouldHoldChildren ? (
        <div className="flex min-h-[40vh] items-center justify-center">
          <div
            aria-label="Loading"
            className="h-6 w-6 animate-spin rounded-full border-2 border-sage-200 border-t-sage-600"
          />
        </div>
      ) : (
        children
      )}
    </Providers>
  );
}
