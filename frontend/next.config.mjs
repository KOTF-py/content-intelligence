import { withSentryConfig } from '@sentry/nextjs/config';

/** @type {import('next').NextConfig} */
const internalApiOrigin = (process.env.CSIP_SERVER_API_ORIGIN || 'http://localhost:8001').replace(/\/$/, '');

const clerkSources = 'https://*.clerk.accounts.dev https://*.clerk.com https://challenges.cloudflare.com';
const isDevelopment = process.env.NODE_ENV === 'development';

export function buildContentSecurityPolicy({ allowUnsafeEval = isDevelopment } = {}) {
  const scriptSources = ["'self'", "'unsafe-inline'", ...clerkSources.split(' ')];
  if (allowUnsafeEval) {
    scriptSources.push("'unsafe-eval'");
  }

  return [
    "default-src 'self'",
    "base-uri 'self'",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "form-action 'self'",
    "img-src 'self' data: blob: https:",
    "font-src 'self' data:",
    "style-src 'self' 'unsafe-inline'",
    `script-src ${scriptSources.join(' ')}`,
    `connect-src 'self' ${clerkSources} https://*.sentry.io https://*.ingest.sentry.io`,
    `frame-src ${clerkSources}`,
    "worker-src 'self' blob:",
  ].join('; ');
}

export const contentSecurityPolicy = buildContentSecurityPolicy();

export const securityHeaders = [
  { key: 'Content-Security-Policy', value: contentSecurityPolicy },
  { key: 'Strict-Transport-Security', value: 'max-age=63072000; includeSubDomains; preload' },
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'no-referrer' },
  { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
  { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
  { key: 'Cross-Origin-Resource-Policy', value: 'same-origin' },
  { key: 'X-DNS-Prefetch-Control', value: 'off' },
];

if (!isDevelopment && process.env.CSIP_BYPASS_CLERK_MIDDLEWARE === 'true') {
  throw new Error('CSIP_BYPASS_CLERK_MIDDLEWARE is for development only. Unset it before building or running in production.');
}

const nextConfig = {
  ...(process.env.NEXT_PUBLIC_CSIP_AUTH === 'local' ? { experimental: { proxyTimeout: 125000 } } : {}),
  ...(process.env.CSIP_NATIVE === 'true' ? {} : { output: 'standalone' }),
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: securityHeaders,
      },
    ];
  },
  async rewrites() {
    return {
      fallback: [
        {
          source: '/api/v1/:path*',
          destination: `${internalApiOrigin}/api/v1/:path*`,
        },
        {
          source: '/api/health',
          destination: `${internalApiOrigin}/health`,
        },
        {
          source: '/api/health/:path*',
          destination: `${internalApiOrigin}/health/:path*`,
        },
      ],
    };
  },
};

export default process.env.NEXT_PUBLIC_SENTRY_DSN
  ? withSentryConfig(nextConfig, { silent: true, webpack: { treeshake: { removeDebugLogging: true } } })
  : nextConfig;
