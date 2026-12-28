import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { useEffect, useState } from 'react';
import { ClerkAppProviders } from '@/components/providers/ClerkAppProviders';
import { clearAuthTokenGetter, getAuthToken } from '@/lib/auth/token-store';

const authState = vi.hoisted(() => ({
  value: {
    isLoaded: false,
    isSignedIn: false,
    getToken: vi.fn<() => Promise<string | null>>(),
  },
}));

vi.mock('@clerk/nextjs', () => ({
  useAuth: () => authState.value,
}));

function TokenReadingChild() {
  const [token, setToken] = useState('pending');

  useEffect(() => {
    void getAuthToken().then((value) => {
      setToken(value ?? 'null');
    });
  }, []);

  return <div>token:{token}</div>;
}

describe('ClerkAppProviders', () => {
  afterEach(() => {
    clearAuthTokenGetter();
    vi.clearAllMocks();
    authState.value = {
      isLoaded: false,
      isSignedIn: false,
      getToken: vi.fn<() => Promise<string | null>>(),
    };
  });

  it('holds children while Clerk is loading', () => {
    render(
      <ClerkAppProviders>
        <div>dashboard child</div>
      </ClerkAppProviders>
    );

    expect(screen.getByLabelText('Loading')).toBeInTheDocument();
    expect(screen.queryByText('dashboard child')).not.toBeInTheDocument();
  });

  it('registers the signed-in token bridge before dashboard children read auth tokens', async () => {
    authState.value = {
      isLoaded: true,
      isSignedIn: true,
      getToken: vi.fn().mockResolvedValue('session-token'),
    };

    render(
      <ClerkAppProviders>
        <TokenReadingChild />
      </ClerkAppProviders>
    );

    await waitFor(() => {
      expect(screen.getByText('token:session-token')).toBeInTheDocument();
    });
    expect(authState.value.getToken).toHaveBeenCalledOnce();
  });

  it('renders signed-out public children without an auth token', async () => {
    authState.value = {
      isLoaded: true,
      isSignedIn: false,
      getToken: vi.fn().mockResolvedValue('unexpected-token'),
    };

    render(
      <ClerkAppProviders>
        <TokenReadingChild />
      </ClerkAppProviders>
    );

    await waitFor(() => {
      expect(screen.getByText('token:null')).toBeInTheDocument();
    });
    expect(authState.value.getToken).not.toHaveBeenCalled();
  });
});
