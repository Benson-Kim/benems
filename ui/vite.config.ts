import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

const apiTarget = process.env.VITE_DEV_PROXY_TARGET ?? 'http://127.0.0.1:8000'

// The API is reached through the dev server so the browser only ever talks to one origin
const apiProxy = {
  '/api': { target: apiTarget },
  '/health': { target: apiTarget },
}

const localHosts = ['127.0.0.1', 'localhost']

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // Bind strictly to loopback to prevent network-reachable dev server exposure (CVE-2026-140097).
    host: '127.0.0.1',
    strictPort: true,
    proxy: apiProxy,
    cors: false,
    allowedHosts: localHosts,
    // Setting deny replaces the built-in list rather than adding to it, so every built-in entry is repeated here
    fs: { strict: true, deny: ['.env', '.env.*', '*.{crt,pem,key,p12,pfx,cer,der}', '.npmrc', '.yarnrc.yml', '**/.git/**'] },
  },
  preview: {
    host: '127.0.0.1',
    strictPort: true,
    cors: false,
    allowedHosts: localHosts,
    headers: {
      // React applies style props through the style object, which this policy allows; only style
      // attributes written into markup would need 'unsafe-inline', and the app writes none
      'Content-Security-Policy': [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
      ].join('; '),
      'X-Frame-Options': 'DENY',
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'no-referrer',
      'Cache-Control': 'no-store',
    },
  },
  build: {
    sourcemap: false,
  },
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
})
