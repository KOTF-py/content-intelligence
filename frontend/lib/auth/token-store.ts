type AuthTokenGetter = () => Promise<string | null>;

let authTokenGetter: AuthTokenGetter | null = null;
let authTokenGeneration = 0;

export function registerAuthTokenGetter(getter: AuthTokenGetter) {
  authTokenGeneration += 1;
  authTokenGetter = getter;
}

export function clearAuthTokenGetter() {
  authTokenGeneration += 1;
  authTokenGetter = null;
}

export async function getAuthToken() {
  const getter = authTokenGetter;
  const generation = authTokenGeneration;
  if (!getter) return null;

  const token = await getter();
  if (authTokenGetter !== getter || authTokenGeneration !== generation) {
    return null;
  }
  return token;
}
