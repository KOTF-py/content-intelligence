import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearAuthTokenGetter, getAuthToken, registerAuthTokenGetter } from '@/lib/auth/token-store';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((promiseResolve) => {
    resolve = promiseResolve;
  });
  return { promise, resolve };
}

describe('auth token store', () => {
  afterEach(() => {
    clearAuthTokenGetter();
  });

  it('returns null when no getter is registered', async () => {
    await expect(getAuthToken()).resolves.toBeNull();
  });

  it('returns tokens from the active getter', async () => {
    const getter = vi.fn().mockResolvedValue('token-1');
    registerAuthTokenGetter(getter);

    await expect(getAuthToken()).resolves.toBe('token-1');
    expect(getter).toHaveBeenCalledOnce();
  });

  it('clears the active getter', async () => {
    registerAuthTokenGetter(vi.fn().mockResolvedValue('token-1'));
    clearAuthTokenGetter();

    await expect(getAuthToken()).resolves.toBeNull();
  });

  it('invalidates an in-flight token when the getter is cleared', async () => {
    const pending = deferred<string | null>();
    registerAuthTokenGetter(() => pending.promise);

    const tokenPromise = getAuthToken();
    clearAuthTokenGetter();
    pending.resolve('stale-token');

    await expect(tokenPromise).resolves.toBeNull();
  });

  it('invalidates an in-flight token when the getter is replaced', async () => {
    const pending = deferred<string | null>();
    registerAuthTokenGetter(() => pending.promise);

    const tokenPromise = getAuthToken();
    registerAuthTokenGetter(() => Promise.resolve('fresh-token'));
    pending.resolve('stale-token');

    await expect(tokenPromise).resolves.toBeNull();
    await expect(getAuthToken()).resolves.toBe('fresh-token');
  });
});
