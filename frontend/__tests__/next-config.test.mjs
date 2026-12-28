import { describe, expect, it } from 'vitest';

import nextConfig, {
  buildContentSecurityPolicy,
  contentSecurityPolicy,
  securityHeaders,
} from '../next.config.mjs';

function headerMap(headers) {
  return Object.fromEntries(headers.map((header) => [header.key, header.value]));
}

describe('next security config', () => {
  it('sets enterprise security headers including CSP and HSTS', async () => {
    const routes = await nextConfig.headers();
    const headers = headerMap(routes[0].headers);

    expect(routes[0].source).toBe('/(.*)');
    expect(headers['Content-Security-Policy']).toBe(contentSecurityPolicy);
    expect(headers['Content-Security-Policy']).toContain("frame-ancestors 'none'");
    expect(headers['Content-Security-Policy']).toContain("object-src 'none'");
    expect(headers['Content-Security-Policy']).toContain("base-uri 'self'");
    expect(headers['Content-Security-Policy']).toContain('https://*.clerk.com');
    expect(headers['Content-Security-Policy']).not.toContain("'unsafe-eval'");
    expect(headers['Strict-Transport-Security']).toContain('max-age=63072000');
    expect(headers['Cross-Origin-Opener-Policy']).toBe('same-origin');
    expect(headers['Cross-Origin-Resource-Policy']).toBe('same-origin');
    expect(headers['X-Frame-Options']).toBe('DENY');
    expect(headers['X-Content-Type-Options']).toBe('nosniff');
  });

  it('keeps API rewrites scoped to explicit backend paths', async () => {
    const rewrites = await nextConfig.rewrites();
    const sources = rewrites.fallback.map((rewrite) => rewrite.source);

    expect(sources).toEqual(['/api/v1/:path*', '/api/health', '/api/health/:path*']);
  });

  it('allows unsafe eval only when explicitly requested for local development', () => {
    const productionPolicy = buildContentSecurityPolicy({ allowUnsafeEval: false });
    const developmentPolicy = buildContentSecurityPolicy({ allowUnsafeEval: true });

    expect(productionPolicy).not.toContain("'unsafe-eval'");
    expect(developmentPolicy).toContain("'unsafe-eval'");
  });

  it('exports one canonical header list used by Next', async () => {
    const routes = await nextConfig.headers();

    expect(routes[0].headers).toBe(securityHeaders);
  });
});
